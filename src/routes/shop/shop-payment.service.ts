import { createHmac, timingSafeEqual } from 'node:crypto';
import {
  BadRequestException,
  ConflictException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { Prisma } from '../../generated/prisma/client';
import { PrismaService } from '../shared/prisma/prisma.service';
import { ShopOrderLifecycleService } from './shop-order-lifecycle.service';

export type VnpayIpnResult = {
  RspCode: '00' | '01' | '02' | '04' | '97' | '99';
  Message: string;
};

export type GatewayCallbackOutcome = {
  ok: boolean;
  gateway: 'vnpay';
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

function extractOrderCode(ref?: string): string {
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

  isVnpayConfigured(): boolean {
    const cfg = this.getVnpayConfig();
    return Boolean(cfg.tmnCode && cfg.hashSecret);
  }

  getAvailability() {
    return {
      vnpayAvailable: this.isVnpayConfigured(),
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
    expectedMethod: 'VNPAY',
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
