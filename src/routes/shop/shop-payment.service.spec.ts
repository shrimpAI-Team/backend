import { createHmac } from 'node:crypto';
import type { ConfigService } from '@nestjs/config';
import type { PrismaService } from '../shared/prisma/prisma.service';
import type { ShopOrderLifecycleService } from './shop-order-lifecycle.service';
import { ShopPaymentService } from './shop-payment.service';

jest.mock('@nestjs/config', () => ({ ConfigService: class {} }));
jest.mock('../shared/prisma/prisma.service', () => ({
  PrismaService: class {},
}));
jest.mock('./shop-order-lifecycle.service', () => ({
  ShopOrderLifecycleService: class {},
}));

function makeService(overrides: Record<string, string> = {}) {
  const envMap: Record<string, string> = {
    VNP_TMN_CODE: 'TESTTMN01',
    VNP_HASH_SECRET: 'VNPAY_TEST_SECRET_KEY_123456',
    VNP_URL: 'https://sandbox.vnpayment.vn/paymentv2/vpcpay.html',
    VNP_RETURN_URL: 'http://127.0.0.1:4000/shrimp-shop/payments/vnpay-return',
    MOMO_PARTNER_CODE: 'MOMOTEST',
    MOMO_ACCESS_KEY: 'MOMO_ACCESS_123',
    MOMO_SECRET_KEY: 'MOMO_SECRET_123',
    MOMO_ENDPOINT: 'https://test-payment.momo.vn/v2/gateway/api/create',
    MOMO_REDIRECT_URL: 'http://127.0.0.1:4000/shrimp-shop/payments/momo-return',
    MOMO_IPN_URL: 'http://127.0.0.1:4000/shrimp-shop/payments/momo-ipn',
    FRONTEND_URL: 'http://localhost:5174',
    ...overrides,
  };

  const prisma = {
    shrimpOrder: {
      findFirst: jest.fn(),
      findUnique: jest.fn(),
      updateMany: jest.fn(),
    },
  };

  const config = {
    get: jest.fn((key: string) => envMap[key]),
  };

  const lifecycle = {
    getOnlineOrderExpiryMs: jest.fn(() => 15 * 60_000),
    closeUnpaidOrderAndRestoreStock: jest.fn(),
  };

  const service = new ShopPaymentService(
    prisma as unknown as PrismaService,
    config as unknown as ConfigService,
    lifecycle as unknown as ShopOrderLifecycleService,
  );

  return { service, prisma, lifecycle, envMap };
}

function signVnpay(params: Record<string, string>, secret: string): string {
  const signData = Object.keys(params)
    .filter((k) => k !== 'vnp_SecureHash' && k !== 'vnp_SecureHashType' && params[k])
    .sort()
    .map(
      (k) =>
        `${encodeURIComponent(k)}=${encodeURIComponent(params[k]).replace(/%20/g, '+')}`,
    )
    .join('&');
  return createHmac('sha512', secret)
    .update(Buffer.from(signData, 'utf-8'))
    .digest('hex');
}

function signMomoCallback(
  payload: Record<string, string | number>,
  accessKey: string,
  secretKey: string,
): string {
  const raw = [
    `accessKey=${accessKey}`,
    `amount=${payload.amount ?? ''}`,
    `extraData=${payload.extraData ?? ''}`,
    `message=${payload.message ?? ''}`,
    `orderId=${payload.orderId ?? ''}`,
    `orderInfo=${payload.orderInfo ?? ''}`,
    `orderType=${payload.orderType ?? ''}`,
    `partnerCode=${payload.partnerCode ?? ''}`,
    `payType=${payload.payType ?? ''}`,
    `requestId=${payload.requestId ?? ''}`,
    `responseTime=${payload.responseTime ?? ''}`,
    `resultCode=${payload.resultCode ?? ''}`,
    `transId=${payload.transId ?? ''}`,
  ].join('&');
  return createHmac('sha256', secretKey).update(raw).digest('hex');
}

describe('ShopPaymentService (VNPay & MoMo)', () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('creates a signed VNPay 2.1.0 URL with amount multiplied by 100', async () => {
    const { service, prisma, envMap } = makeService();
    prisma.shrimpOrder.findFirst.mockResolvedValue({
      id: 'order-1',
      code: 'TOMABC123',
      userId: 'user-1',
      paymentMethod: 'VNPAY',
      total: 455000,
      paidAt: null,
      closedAt: null,
      createdAt: new Date(),
    });

    const result = await service.createVnpayPaymentUrl(
      'order-1',
      'user-1',
      '::ffff:127.0.0.1',
    );
    const url = new URL(result.paymentUrl);

    expect(url.origin + url.pathname).toBe(envMap.VNP_URL);
    expect(url.searchParams.get('vnp_Amount')).toBe('45500000');
    expect(url.searchParams.get('vnp_IpAddr')).toBe('127.0.0.1');
    expect(url.searchParams.get('vnp_TxnRef')).toMatch(/^TOMABC123-/);

    const queryObj: Record<string, string> = {};
    url.searchParams.forEach((value, key) => {
      queryObj[key] = value;
    });
    expect(service.verifyVnpaySignature(queryObj)).toBe(true);
  });

  it('confirms VNPay IPN when HMAC-SHA512 and amount match', async () => {
    const { service, prisma, envMap } = makeService();
    prisma.shrimpOrder.findUnique.mockResolvedValue({
      id: 'order-1',
      code: 'TOMABC123',
      total: 455000,
      paidAt: null,
      closedAt: null,
      createdAt: new Date(),
    });
    prisma.shrimpOrder.updateMany.mockResolvedValue({ count: 1 });

    const ipnParams: Record<string, string> = {
      vnp_TmnCode: envMap.VNP_TMN_CODE,
      vnp_Amount: '45500000',
      vnp_TxnRef: 'TOMABC123-K1',
      vnp_ResponseCode: '00',
      vnp_TransactionStatus: '00',
      vnp_TransactionNo: '14299881',
      vnp_BankCode: 'NCB',
      vnp_PayDate: '20261214103000',
    };
    ipnParams.vnp_SecureHash = signVnpay(ipnParams, envMap.VNP_HASH_SECRET);

    const res = await service.handleVnpayIpn(ipnParams);
    expect(res).toEqual({ RspCode: '00', Message: 'Confirm Success' });
    expect(prisma.shrimpOrder.updateMany).toHaveBeenCalledWith(
      expect.objectContaining({
        where: { id: 'order-1', paidAt: null, closedAt: null },
        data: expect.objectContaining({
          paymentTransactionId: '14299881',
        }),
      }),
    );
  });

  it('rejects tampered VNPay IPN checksum (97) and wrong amount (04)', async () => {
    const { service, prisma, envMap } = makeService();
    const tampered = await service.handleVnpayIpn({
      vnp_TmnCode: envMap.VNP_TMN_CODE,
      vnp_Amount: '45500000',
      vnp_TxnRef: 'TOMABC123',
      vnp_ResponseCode: '00',
      vnp_TransactionStatus: '00',
      vnp_SecureHash: 'bad-signature',
    });
    expect(tampered.RspCode).toBe('97');
    expect(prisma.shrimpOrder.updateMany).not.toHaveBeenCalled();

    prisma.shrimpOrder.findUnique.mockResolvedValue({
      id: 'order-1',
      code: 'TOMABC123',
      total: 455000,
      paidAt: null,
      closedAt: null,
      createdAt: new Date(),
    });
    const wrongAmount: Record<string, string> = {
      vnp_TmnCode: envMap.VNP_TMN_CODE,
      vnp_Amount: '100000',
      vnp_TxnRef: 'TOMABC123',
      vnp_ResponseCode: '00',
      vnp_TransactionStatus: '00',
    };
    wrongAmount.vnp_SecureHash = signVnpay(wrongAmount, envMap.VNP_HASH_SECRET);

    const amountRes = await service.handleVnpayIpn(wrongAmount);
    expect(amountRes.RspCode).toBe('04');
    expect(prisma.shrimpOrder.updateMany).not.toHaveBeenCalled();
  });

  it('returns RspCode 02 idempotently when VNPay order is already paid', async () => {
    const { service, prisma, envMap } = makeService();
    prisma.shrimpOrder.findUnique.mockResolvedValue({
      id: 'order-1',
      code: 'TOMABC123',
      total: 455000,
      paidAt: new Date('2026-12-14T03:00:00Z'),
      closedAt: null,
      paymentTransactionId: '14299881',
    });

    const params: Record<string, string> = {
      vnp_TmnCode: envMap.VNP_TMN_CODE,
      vnp_Amount: '45500000',
      vnp_TxnRef: 'TOMABC123',
      vnp_ResponseCode: '00',
      vnp_TransactionStatus: '00',
    };
    params.vnp_SecureHash = signVnpay(params, envMap.VNP_HASH_SECRET);

    const res = await service.handleVnpayIpn(params);
    expect(res.RspCode).toBe('02');
    expect(prisma.shrimpOrder.updateMany).not.toHaveBeenCalled();
  });

  it('creates a signed MoMo payment session and validates MoMo IPN signature', async () => {
    const { service, prisma, envMap } = makeService();
    prisma.shrimpOrder.findFirst.mockResolvedValue({
      id: 'order-2',
      code: 'TOMMOMO99',
      userId: 'user-1',
      paymentMethod: 'MOMO',
      total: 250000,
      paidAt: null,
      closedAt: null,
      createdAt: new Date(),
    });

    const fetchSpy = jest.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true,
      json: async () => ({
        resultCode: 0,
        payUrl: 'https://test-payment.momo.vn/pay/abc',
        qrCodeUrl: 'momo://app?action=payWithApp&amount=250000',
      }),
    } as Response);

    const created = await service.createMomoPayment('order-2', 'user-1');
    expect(created.payUrl).toBe('https://test-payment.momo.vn/pay/abc');
    expect(created.qrDataUrl).toMatch(/^data:image\/png;base64,/);
    expect(fetchSpy).toHaveBeenCalledTimes(1);

    const extraData = Buffer.from(
      JSON.stringify({ orderCode: 'TOMMOMO99' }),
      'utf8',
    ).toString('base64');
    prisma.shrimpOrder.findUnique.mockResolvedValue({
      id: 'order-2',
      code: 'TOMMOMO99',
      total: 250000,
      paidAt: null,
      closedAt: null,
      createdAt: new Date(),
    });
    prisma.shrimpOrder.updateMany.mockResolvedValue({ count: 1 });

    const ipnBody: Record<string, string | number> = {
      partnerCode: envMap.MOMO_PARTNER_CODE,
      orderId: 'TOMMOMO99_ABC',
      requestId: 'TOMMOMO99-ABC',
      amount: 250000,
      orderInfo: 'Thanh toan don hang TOMMOMO99',
      orderType: 'momo_wallet',
      transId: 400123456,
      resultCode: 0,
      message: 'Successful.',
      payType: 'qr',
      responseTime: 1700000000000,
      extraData,
    };
    ipnBody.signature = signMomoCallback(
      ipnBody,
      envMap.MOMO_ACCESS_KEY,
      envMap.MOMO_SECRET_KEY,
    );

    await service.handleMomoIpn(ipnBody);
    expect(prisma.shrimpOrder.updateMany).toHaveBeenCalledWith(
      expect.objectContaining({
        where: { id: 'order-2', paidAt: null, closedAt: null },
        data: expect.objectContaining({
          paymentTransactionId: '400123456',
        }),
      }),
    );

    prisma.shrimpOrder.updateMany.mockClear();
    await service.handleMomoIpn({ ...ipnBody, signature: 'tampered' });
    expect(prisma.shrimpOrder.updateMany).not.toHaveBeenCalled();
  });

  it('uses the first origin from comma-separated FRONTEND_URL when building return redirect', () => {
    const { service } = makeService({
      FRONTEND_URL:
        'http://localhost:5174,http://localhost:5175,http://localhost:5173',
    });
    const url = service.getFrontendOrdersUrl({
      ok: true,
      gateway: 'vnpay',
      orderCode: 'TOM123',
    });
    expect(url.startsWith('http://localhost:5174/products?')).toBe(true);
  });

  it('closes unpaid order and restores stock when VNPay returns vnp_ResponseCode=24', async () => {
    const { service, prisma, lifecycle, envMap } = makeService({
      PAYMENT_ALLOW_VERIFIED_RETURN_FALLBACK: 'false',
    });
    prisma.shrimpOrder.findUnique.mockResolvedValue({
      id: 'order-cancel',
      code: 'TOMCANCEL1',
      total: 300000,
      paidAt: null,
      closedAt: null,
    });

    const params: Record<string, string> = {
      vnp_TmnCode: envMap.VNP_TMN_CODE,
      vnp_Amount: '30000000',
      vnp_TxnRef: 'TOMCANCEL1-X1',
      vnp_ResponseCode: '24',
      vnp_TransactionStatus: '02',
    };
    params.vnp_SecureHash = signVnpay(params, envMap.VNP_HASH_SECRET);

    const outcome = await service.handleVnpayReturn(params);
    expect(outcome.ok).toBe(false);
    expect(lifecycle.closeUnpaidOrderAndRestoreStock).toHaveBeenCalledWith(
      'order-cancel',
      expect.objectContaining({
        gateway: 'VNPAY',
        reason: 'CANCELLED_BY_USER',
        vnp_ResponseCode: '24',
      }),
    );
  });

  it('rejects expired VNPAY order (>15m) and immediately closes and restores stock', async () => {
    const { service, prisma, lifecycle } = makeService();
    prisma.shrimpOrder.findFirst.mockResolvedValue({
      id: 'order-old',
      code: 'TOMOLD15M',
      userId: 'user-1',
      paymentMethod: 'VNPAY',
      total: 400000,
      paidAt: null,
      closedAt: null,
      createdAt: new Date(Date.now() - 16 * 60_000),
    });

    await expect(
      service.createVnpayPaymentUrl('order-old', 'user-1', '127.0.0.1'),
    ).rejects.toThrow('quá hạn thanh toán 15 phút');

    expect(lifecycle.closeUnpaidOrderAndRestoreStock).toHaveBeenCalledWith(
      'order-old',
      expect.objectContaining({
        gateway: 'VNPAY',
        reason: 'EXPIRED_15M',
      }),
    );
  });
});
