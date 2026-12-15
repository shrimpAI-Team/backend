import { createHmac, timingSafeEqual } from 'node:crypto';
import {
  BadRequestException,
  ConflictException,
  Injectable,
  Logger,
  NotFoundException,
} from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import * as QRCode from 'qrcode';
import { Prisma } from '../../generated/prisma/client';
import { PrismaService } from '../shared/prisma/prisma.service';
import { ShopOrderLifecycleService } from './shop-order-lifecycle.service';

export type VnpayIpnResult = {
  RspCode: '00' | '01' | '02' | '04' | '97' | '99';
  Message: string;
};

export type GatewayCallbackOutcome = {
  ok: boolean;
  gateway: 'vnpay' | 'momo';
  orderCode?: string;
  transactionId?: string;
  reason?: string;
};

function safeCompareHex(expectedHex: string, actualHex?: string): boolean {
  if (!actualHex) return false;
  const expected = Buffer.from(expectedHex.toLowerCase(), 'utf8');
  const actual = Buffer.from(actualHex.trim().toLowerCase(), 'utf8');
  return expected.length === actual.length && timingSafeEqual(expected, actual);
}

function formatVnpayDate(date: Date): string {
  // VNPay requires GMT+7 timestamps in yyyyMMddHHmmss format.
  const vnTime = new Date(date.getTime() + 7 * 60 * 60 * 1000);
  return vnTime.toISOString().replace(/[-:T.Z]/g, '').slice(0, 14);
}

function normalizeClientIp(rawIp?: string): string {
  if (!rawIp) return '127.0.0.1';
  const first = rawIp.split(',')[0]?.trim() || '';
  const cleaned = first.replace(/^::ffff:/, '');
  if (!cleaned || cleaned === '::1') return '127.0.0.1';
  return cleaned;
}

function extractOrderCode(ref?: string, extraData?: string): string {
  if (extraData) {
    try {
      const parsed = JSON.parse(
        Buffer.from(extraData, 'base64').toString('utf8'),
      ) as { orderCode?: unknown };
      if (typeof parsed.orderCode === 'string' && parsed.orderCode.trim()) {
        return parsed.orderCode.trim();
      }
    } catch {
      // Fall back to parsing the transaction reference prefix.
    }
  }
  return (ref || '').split(/[-_]/)[0]?.trim() || '';
}

function buildSortedQueryString(params: Record<string, string>): string {
  return Object.keys(params)
    .filter((key) => params[key] !== undefined && params[key] !== '')
    .sort()
    .map(
      (key) =>
        `${encodeURIComponent(key)}=${encodeURIComponent(params[key]).replace(/%20/g, '+')}`,
    )
    .join('&');
}

@Injectable()
export class ShopPaymentService {
  private readonly logger = new Logger(ShopPaymentService.name);

  constructor(
    private readonly prisma: PrismaService,
    private readonly config: ConfigService,
    private readonly lifecycle: ShopOrderLifecycleService,
  ) {}

  private env(key: string, fallback = ''): string {
    return (
      this.config.get<string>(key) ??
      process.env[key] ??
      fallback
    ).trim();
  }

  private getVnpayConfig() {
    return {
      tmnCode: this.env('VNP_TMN_CODE'),
      hashSecret: this.env('VNP_HASH_SECRET'),
      url: this.env(
        'VNP_URL',
        'https://sandbox.vnpayment.vn/paymentv2/vpcpay.html',
      ),
      returnUrl: this.env(
        'VNP_RETURN_URL',
        `http://127.0.0.1:${this.env('PORT', '4000')}/shrimp-shop/payments/vnpay-return`,
      ),
    };
  }

  private getMomoConfig() {
    const port = this.env('PORT', '4000');
    return {
      partnerCode: this.env('MOMO_PARTNER_CODE'),
      accessKey: this.env('MOMO_ACCESS_KEY'),
      secretKey: this.env('MOMO_SECRET_KEY'),
      endpoint: this.env(
        'MOMO_ENDPOINT',
        'https://test-payment.momo.vn/v2/gateway/api/create',
      ),
      redirectUrl: this.env(
        'MOMO_REDIRECT_URL',
        `http://127.0.0.1:${port}/shrimp-shop/payments/momo-return`,
      ),
      ipnUrl: this.env(
        'MOMO_IPN_URL',
        `http://127.0.0.1:${port}/shrimp-shop/payments/momo-ipn`,
      ),
    };
  }

  isVnpayConfigured(): boolean {
    const cfg = this.getVnpayConfig();
    return Boolean(cfg.tmnCode && cfg.hashSecret);
  }

  isMomoConfigured(): boolean {
    const cfg = this.getMomoConfig();
    return Boolean(cfg.partnerCode && cfg.accessKey && cfg.secretKey);
  }

  getAvailability() {
    return {
      vnpayAvailable: this.isVnpayConfigured(),
      momoAvailable: this.isMomoConfigured(),
    };
  }

  getFrontendOrdersUrl(outcome: GatewayCallbackOutcome): string {
    const rawFrontend =
      this.config.get<string>('frontendUrl') ||
      this.env('FRONTEND_URL', 'http://localhost:5174');
    const frontendUrl = (rawFrontend.split(',')[0] || 'http://localhost:5174')
      .trim()
      .replace(/\/+$/, '');
    const params = new URLSearchParams({
      view: 'orders',
      paymentResult: outcome.ok ? 'success' : 'failed',
      gateway: outcome.gateway,
    });
    if (outcome.orderCode) params.set('orderCode', outcome.orderCode);
    if (outcome.reason) params.set('reason', outcome.reason);
    return `${frontendUrl}/products?${params.toString()}`;
  }

  private allowVerifiedReturnFallback(): boolean {
    const flag = this.env('PAYMENT_ALLOW_VERIFIED_RETURN_FALLBACK');
    if (flag === 'true') return true;
    if (flag === 'false') return false;
    return this.env('NODE_ENV', 'development') !== 'production';
  }

  private async loadOwnedOrderForGateway(
    orderId: string,
    userId: string,
    expectedMethod: 'VNPAY' | 'MOMO',
  ) {
    const order = await this.prisma.shrimpOrder.findFirst({
      where: { id: orderId, userId },
    });
    if (!order) throw new NotFoundException('Không tìm thấy đơn hàng.');
    if (order.paymentMethod !== expectedMethod) {
      throw new BadRequestException(
        `Đơn hàng không sử dụng phương thức ${expectedMethod}.`,
      );
    }
    if (order.closedAt) {
      throw new ConflictException('Đơn hàng đã được hủy hoặc đóng.');
    }
    if (order.paidAt) {
      throw new ConflictException('Đơn hàng này đã được thanh toán.');
    }
    const expiryMs = this.lifecycle.getOnlineOrderExpiryMs();
    if (Date.now() - order.createdAt.getTime() > expiryMs) {
      await this.lifecycle.closeUnpaidOrderAndRestoreStock(order.id, {
        gateway: expectedMethod,
        reason: 'EXPIRED_15M',
      });
      throw new ConflictException(
        'Đơn hàng đã quá hạn thanh toán 15 phút và đã được hủy.',
      );
    }
    return order;
  }

  async createVnpayPaymentUrl(
    orderId: string,
    userId: string,
    rawIp?: string,
  ): Promise<{ paymentUrl: string; orderCode: string; amount: number }> {
    const cfg = this.getVnpayConfig();
    if (!cfg.tmnCode || !cfg.hashSecret) {
      throw new BadRequestException(
        'Cổng VNPay chưa được cấu hình (thiếu VNP_TMN_CODE hoặc VNP_HASH_SECRET trong backend/.env).',
      );
    }
    const order = await this.loadOwnedOrderForGateway(
      orderId,
      userId,
      'VNPAY',
    );
    const now = new Date();
    const expire = new Date(
      now.getTime() + this.lifecycle.getOnlineOrderExpiryMs(),
    );
    const txnRef = `${order.code}-${Date.now().toString(36).toUpperCase()}`;

    const params: Record<string, string> = {
      vnp_Version: '2.1.0',
      vnp_Command: 'pay',
      vnp_TmnCode: cfg.tmnCode,
      vnp_Locale: 'vn',
      vnp_CurrCode: 'VND',
      vnp_TxnRef: txnRef,
      vnp_OrderInfo: `Thanh toan don hang ${order.code}`,
      vnp_OrderType: 'other',
      vnp_Amount: String(order.total * 100),
      vnp_ReturnUrl: cfg.returnUrl,
      vnp_IpAddr: normalizeClientIp(rawIp),
      vnp_CreateDate: formatVnpayDate(now),
      vnp_ExpireDate: formatVnpayDate(expire),
    };

    const signData = buildSortedQueryString(params);
    const secureHash = createHmac('sha512', cfg.hashSecret)
      .update(Buffer.from(signData, 'utf-8'))
      .digest('hex');

    return {
      paymentUrl: `${cfg.url}?${signData}&vnp_SecureHash=${secureHash}`,
      orderCode: order.code,
      amount: order.total,
    };
  }

  verifyVnpaySignature(rawQuery: Record<string, unknown>): boolean {
    const cfg = this.getVnpayConfig();
    if (!cfg.hashSecret) return false;
    const secureHash =
      typeof rawQuery.vnp_SecureHash === 'string'
        ? rawQuery.vnp_SecureHash
        : '';
    if (!secureHash) return false;

    const cleanParams: Record<string, string> = {};
    for (const [key, value] of Object.entries(rawQuery)) {
      if (key === 'vnp_SecureHash' || key === 'vnp_SecureHashType') continue;
      if (typeof value === 'string' && value !== '') {
        cleanParams[key] = value;
      }
    }
    const signData = buildSortedQueryString(cleanParams);
    const expected = createHmac('sha512', cfg.hashSecret)
      .update(Buffer.from(signData, 'utf-8'))
      .digest('hex');

    return safeCompareHex(expected, secureHash);
  }

  private async processVerifiedVnpayPayload(
    query: Record<string, string>,
    persistPayment: boolean,
  ): Promise<{
    ipn: VnpayIpnResult;
    outcome: GatewayCallbackOutcome;
  }> {
    const cfg = this.getVnpayConfig();
    if (!this.verifyVnpaySignature(query)) {
      return {
        ipn: { RspCode: '97', Message: 'Checksum failed' },
        outcome: {
          ok: false,
          gateway: 'vnpay',
          reason: 'Chữ ký VNPay không hợp lệ.',
        },
      };
    }
    if (query.vnp_TmnCode && query.vnp_TmnCode !== cfg.tmnCode) {
      return {
        ipn: { RspCode: '01', Message: 'Invalid TmnCode' },
        outcome: {
          ok: false,
          gateway: 'vnpay',
          reason: 'Mã website VNPay không khớp.',
        },
      };
    }

    const orderCode = extractOrderCode(query.vnp_TxnRef);
    const order = orderCode
      ? await this.prisma.shrimpOrder.findUnique({ where: { code: orderCode } })
      : null;

    if (!order) {
      return {
        ipn: { RspCode: '01', Message: 'Order not found' },
        outcome: {
          ok: false,
          gateway: 'vnpay',
          orderCode,
          reason: 'Không tìm thấy đơn hàng.',
        },
      };
    }

    const expectedAmount = order.total * 100;
    if (Number(query.vnp_Amount) !== expectedAmount) {
      return {
        ipn: { RspCode: '04', Message: 'Amount invalid' },
        outcome: {
          ok: false,
          gateway: 'vnpay',
          orderCode: order.code,
          reason: 'Số tiền thanh toán không khớp với đơn hàng.',
        },
      };
    }

    const isSuccess =
      query.vnp_ResponseCode === '00' &&
      (!query.vnp_TransactionStatus || query.vnp_TransactionStatus === '00');

    if (order.paidAt) {
      return {
        ipn: {
          RspCode: '02',
          Message: 'This order has been updated to the payment status',
        },
        outcome: {
          ok: true,
          gateway: 'vnpay',
          orderCode: order.code,
          transactionId: order.paymentTransactionId ?? query.vnp_TransactionNo,
        },
      };
    }

    if (isSuccess && persistPayment) {
      if (order.closedAt) {
        return {
          ipn: { RspCode: '02', Message: 'Order already closed' },
          outcome: {
            ok: false,
            gateway: 'vnpay',
            orderCode: order.code,
            reason: 'Đơn hàng đã bị hủy trước đó.',
          },
        };
      }
      const transactionId =
        query.vnp_TransactionNo || query.vnp_BankTranNo || query.vnp_TxnRef;
      await this.markOrderPaidIfUnpaid(order.id, transactionId, {
        gateway: 'VNPAY',
        vnp_TxnRef: query.vnp_TxnRef,
        vnp_TransactionNo: query.vnp_TransactionNo,
        vnp_BankCode: query.vnp_BankCode,
        vnp_PayDate: query.vnp_PayDate,
        vnp_ResponseCode: query.vnp_ResponseCode,
      });
    } else if (!isSuccess && !order.closedAt) {
      await this.lifecycle.closeUnpaidOrderAndRestoreStock(order.id, {
        gateway: 'VNPAY',
        reason:
          query.vnp_ResponseCode === '24'
            ? 'CANCELLED_BY_USER'
            : 'GATEWAY_FAILED',
        vnp_TxnRef: query.vnp_TxnRef,
        vnp_ResponseCode: query.vnp_ResponseCode,
        vnp_TransactionStatus: query.vnp_TransactionStatus,
      });
    }

    return {
      ipn: { RspCode: '00', Message: 'Confirm Success' },
      outcome: {
        ok: isSuccess,
        gateway: 'vnpay',
        orderCode: order.code,
        transactionId: query.vnp_TransactionNo,
        ...(isSuccess
          ? {}
          : {
              reason: `Thanh toán VNPay chưa thành công (mã ${query.vnp_ResponseCode || 'unknown'}).`,
            }),
      },
    };
  }

  async handleVnpayIpn(rawQuery: Record<string, string>): Promise<VnpayIpnResult> {
    const { ipn } = await this.processVerifiedVnpayPayload(rawQuery, true);
    return ipn;
  }

  async handleVnpayReturn(
    rawQuery: Record<string, string>,
  ): Promise<GatewayCallbackOutcome> {
    const { outcome } = await this.processVerifiedVnpayPayload(
      rawQuery,
      this.allowVerifiedReturnFallback(),
    );
    return outcome;
  }

  async createMomoPayment(
    orderId: string,
    userId: string,
  ): Promise<{
    payUrl: string;
    qrCodeUrl: string | null;
    qrDataUrl: string;
    orderCode: string;
    amount: number;
  }> {
    const cfg = this.getMomoConfig();
    if (!cfg.partnerCode || !cfg.accessKey || !cfg.secretKey) {
      throw new BadRequestException(
        'Cổng MoMo chưa được cấu hình (thiếu MOMO_PARTNER_CODE, MOMO_ACCESS_KEY hoặc MOMO_SECRET_KEY trong backend/.env).',
      );
    }
    const order = await this.loadOwnedOrderForGateway(orderId, userId, 'MOMO');

    const timestamp = Date.now().toString(36).toUpperCase();
    const requestId = `${order.code}-${timestamp}`;
    const momoOrderId = `${order.code}_${timestamp}`;
    const amount = order.total;
    const orderInfo = `Thanh toan don hang ${order.code}`;
    const requestType = 'payWithMethod';
    const extraData = Buffer.from(
      JSON.stringify({ orderCode: order.code }),
      'utf8',
    ).toString('base64');

    const rawSignature = [
      `accessKey=${cfg.accessKey}`,
      `amount=${amount}`,
      `extraData=${extraData}`,
      `ipnUrl=${cfg.ipnUrl}`,
      `orderId=${momoOrderId}`,
      `orderInfo=${orderInfo}`,
      `partnerCode=${cfg.partnerCode}`,
      `redirectUrl=${cfg.redirectUrl}`,
      `requestId=${requestId}`,
      `requestType=${requestType}`,
    ].join('&');

    const signature = createHmac('sha256', cfg.secretKey)
      .update(rawSignature)
      .digest('hex');

    let response: globalThis.Response;
    try {
      response = await fetch(cfg.endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        body: JSON.stringify({
          partnerCode: cfg.partnerCode,
          partnerName: 'ShrimpAI',
          storeId: 'ShrimpAI',
          requestId,
          amount,
          orderId: momoOrderId,
          orderInfo,
          redirectUrl: cfg.redirectUrl,
          ipnUrl: cfg.ipnUrl,
          lang: 'vi',
          requestType,
          autoCapture: true,
          extraData,
          signature,
        }),
      });
    } catch (err) {
      this.logger.warn(
        `MoMo create fetch error (${cfg.endpoint}): ${err instanceof Error ? err.message : String(err)}`,
      );
      throw new BadRequestException(
        'Không thể kết nối tới cổng thanh toán MoMo.',
      );
    }

    const payload = (await response.json().catch(() => null)) as {
      resultCode?: number;
      message?: string;
      payUrl?: string;
      qrCodeUrl?: string;
    } | null;

    if (!response.ok || !payload || payload.resultCode !== 0 || !payload.payUrl) {
      this.logger.warn(
        `MoMo create rejected (${cfg.endpoint}) status=${response.status} resultCode=${payload?.resultCode ?? 'none'} message=${payload?.message ?? 'non-json'}`,
      );
      throw new BadRequestException(
        payload?.message ||
          `Cổng MoMo từ chối tạo giao dịch thanh toán (HTTP ${response.status}).`,
      );
    }

    const qrTarget = payload.qrCodeUrl || payload.payUrl;
    const qrDataUrl = await QRCode.toDataURL(qrTarget, {
      width: 280,
      margin: 1,
    });

    return {
      payUrl: payload.payUrl,
      qrCodeUrl: payload.qrCodeUrl ?? null,
      qrDataUrl,
      orderCode: order.code,
      amount: order.total,
    };
  }

  verifyMomoSignature(payload: Record<string, unknown>): boolean {
    const cfg = this.getMomoConfig();
    if (!cfg.accessKey || !cfg.secretKey) return false;
    const signature =
      typeof payload.signature === 'string' ? payload.signature : '';
    if (!signature) return false;

    const field = (key: string) =>
      payload[key] === undefined || payload[key] === null
        ? ''
        : String(payload[key]);

    const rawSignature = [
      `accessKey=${cfg.accessKey}`,
      `amount=${field('amount')}`,
      `extraData=${field('extraData')}`,
      `message=${field('message')}`,
      `orderId=${field('orderId')}`,
      `orderInfo=${field('orderInfo')}`,
      `orderType=${field('orderType')}`,
      `partnerCode=${field('partnerCode')}`,
      `payType=${field('payType')}`,
      `requestId=${field('requestId')}`,
      `responseTime=${field('responseTime')}`,
      `resultCode=${field('resultCode')}`,
      `transId=${field('transId')}`,
    ].join('&');

    const expected = createHmac('sha256', cfg.secretKey)
      .update(rawSignature)
      .digest('hex');

    return safeCompareHex(expected, signature);
  }

  private async processVerifiedMomoPayload(
    payload: Record<string, unknown>,
    persistPayment: boolean,
  ): Promise<GatewayCallbackOutcome> {
    const cfg = this.getMomoConfig();
    if (!this.verifyMomoSignature(payload)) {
      return {
        ok: false,
        gateway: 'momo',
        reason: 'Chữ ký MoMo không hợp lệ.',
      };
    }

    const partnerCode =
      typeof payload.partnerCode === 'string' ? payload.partnerCode : '';
    if (partnerCode && partnerCode !== cfg.partnerCode) {
      return {
        ok: false,
        gateway: 'momo',
        reason: 'Partner code MoMo không khớp.',
      };
    }

    const orderCode = extractOrderCode(
      typeof payload.orderId === 'string' ? payload.orderId : undefined,
      typeof payload.extraData === 'string' ? payload.extraData : undefined,
    );
    const order = orderCode
      ? await this.prisma.shrimpOrder.findUnique({ where: { code: orderCode } })
      : null;

    if (!order) {
      return {
        ok: false,
        gateway: 'momo',
        orderCode,
        reason: 'Không tìm thấy đơn hàng.',
      };
    }

    if (Number(payload.amount) !== order.total) {
      return {
        ok: false,
        gateway: 'momo',
        orderCode: order.code,
        reason: 'Số tiền thanh toán MoMo không khớp.',
      };
    }

    const isSuccess = Number(payload.resultCode) === 0;
    const transactionId =
      payload.transId !== undefined && payload.transId !== null
        ? String(payload.transId)
        : undefined;

    if (order.paidAt) {
      return {
        ok: true,
        gateway: 'momo',
        orderCode: order.code,
        transactionId: order.paymentTransactionId ?? transactionId,
      };
    }

    if (isSuccess && persistPayment) {
      if (order.closedAt) {
        return {
          ok: false,
          gateway: 'momo',
          orderCode: order.code,
          reason: 'Đơn hàng đã bị hủy trước đó.',
        };
      }
      await this.markOrderPaidIfUnpaid(order.id, transactionId || order.code, {
        gateway: 'MOMO',
        orderId: payload.orderId,
        requestId: payload.requestId,
        transId: transactionId,
        payType: payload.payType,
        resultCode: payload.resultCode,
        responseTime: payload.responseTime,
      });
    } else if (!isSuccess && !order.closedAt) {
      await this.lifecycle.closeUnpaidOrderAndRestoreStock(order.id, {
        gateway: 'MOMO',
        reason:
          Number(payload.resultCode) === 1006
            ? 'CANCELLED_BY_USER'
            : 'GATEWAY_FAILED',
        orderId: payload.orderId,
        requestId: payload.requestId,
        resultCode: payload.resultCode,
        message: payload.message,
      });
    }

    return {
      ok: isSuccess,
      gateway: 'momo',
      orderCode: order.code,
      transactionId,
      ...(isSuccess
        ? {}
        : {
            reason:
              typeof payload.message === 'string' && payload.message
                ? payload.message
                : 'Thanh toán MoMo chưa thành công.',
          }),
    };
  }

  async handleMomoIpn(body: Record<string, unknown>): Promise<void> {
    await this.processVerifiedMomoPayload(body, true);
  }

  async handleMomoReturn(
    query: Record<string, string>,
  ): Promise<GatewayCallbackOutcome> {
    return this.processVerifiedMomoPayload(
      query,
      this.allowVerifiedReturnFallback(),
    );
  }

  private async markOrderPaidIfUnpaid(
    orderId: string,
    transactionId: string,
    gatewayPayload: Record<string, unknown>,
  ) {
    await this.prisma.shrimpOrder.updateMany({
      where: { id: orderId, paidAt: null, closedAt: null },
      data: {
        paidAt: new Date(),
        paymentTransactionId: transactionId,
        paymentGatewayPayload: gatewayPayload as Prisma.InputJsonValue,
      },
    });
  }
}
