import type { ConfigService } from '@nestjs/config';
import type { PrismaService } from '../shared/prisma/prisma.service';
import { ShopOrderLifecycleService } from './shop-order-lifecycle.service';

jest.mock('@nestjs/config', () => ({ ConfigService: class {} }));
jest.mock('../shared/prisma/prisma.service', () => ({
  PrismaService: class {},
}));

function makeLifecycleService(overrides: Record<string, string> = {}) {
  const tx = {
    shrimpOrder: {
      updateMany: jest.fn(),
      findUnique: jest.fn(),
    },
    shrimpProduct: {
      updateMany: jest.fn(),
    },
  };
  const prisma = {
    $transaction: jest.fn(async (cb: (client: typeof tx) => unknown) => cb(tx)),
    shrimpOrder: {
      findMany: jest.fn(),
    },
  };
  const config = {
    get: jest.fn((key: string) => overrides[key]),
  };
  const service = new ShopOrderLifecycleService(
    prisma as unknown as PrismaService,
    config as unknown as ConfigService,
  );
  return { service, prisma, tx };
}

describe('ShopOrderLifecycleService', () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('closes an unpaid order once and restores aggregated product quantities', async () => {
    const { service, tx } = makeLifecycleService();
    tx.shrimpOrder.updateMany.mockResolvedValue({ count: 1 });
    tx.shrimpOrder.findUnique.mockResolvedValue({
      id: 'order-1',
      items: [
        { productId: 'tom_su', size: 'small', quantity: 2 },
        { productId: 'tom_hum', size: 'adult', quantity: 1 },
        { productId: 'tom_su', size: 'adult', quantity: 3 },
      ],
    });
    tx.shrimpProduct.updateMany.mockResolvedValue({ count: 1 });

    const closed = await service.closeUnpaidOrderAndRestoreStock('order-1', {
      reason: 'CANCELLED_BY_USER',
    });

    expect(closed).toBeTruthy();
    expect(tx.shrimpOrder.updateMany).toHaveBeenCalledWith(
      expect.objectContaining({
        where: { id: 'order-1', closedAt: null, paidAt: null },
      }),
    );
    expect(tx.shrimpProduct.updateMany).toHaveBeenCalledTimes(2);
    expect(tx.shrimpProduct.updateMany).toHaveBeenNthCalledWith(1, {
      where: { id: 'tom_hum' },
      data: { stockQuantity: { increment: 1 } },
    });
    expect(tx.shrimpProduct.updateMany).toHaveBeenNthCalledWith(2, {
      where: { id: 'tom_su' },
      data: { stockQuantity: { increment: 5 } },
    });
  });

  it('does not increment stock if order was already closed or already paid', async () => {
    const { service, tx } = makeLifecycleService();
    tx.shrimpOrder.updateMany.mockResolvedValue({ count: 0 });

    const result = await service.closeUnpaidOrderAndRestoreStock('order-1');
    expect(result).toBeNull();
    expect(tx.shrimpOrder.findUnique).not.toHaveBeenCalled();
    expect(tx.shrimpProduct.updateMany).not.toHaveBeenCalled();
  });

  it('sweeps only stale VNPAY/MOMO unpaid orders older than 15 minutes', async () => {
    const { service, prisma, tx } = makeLifecycleService();
    const now = new Date('2026-12-14T12:00:00Z');
    prisma.shrimpOrder.findMany.mockResolvedValue([
      { id: 'order-vnpay', paymentMethod: 'VNPAY' },
    ]);
    tx.shrimpOrder.updateMany.mockResolvedValue({ count: 1 });
    tx.shrimpOrder.findUnique.mockResolvedValue({
      id: 'order-vnpay',
      items: [{ productId: 'tom_su', quantity: 4 }],
    });
    tx.shrimpProduct.updateMany.mockResolvedValue({ count: 1 });

    const count = await service.expireStaleOnlineOrders(now);

    expect(count).toBe(1);
    expect(prisma.shrimpOrder.findMany).toHaveBeenCalledWith(
      expect.objectContaining({
        where: expect.objectContaining({
          paymentMethod: { in: ['VNPAY', 'MOMO'] },
          paidAt: null,
          closedAt: null,
          createdAt: { lte: new Date('2026-12-14T11:45:00.000Z') },
        }),
      }),
    );
    expect(tx.shrimpProduct.updateMany).toHaveBeenCalledWith({
      where: { id: 'tom_su' },
      data: { stockQuantity: { increment: 4 } },
    });
  });
});
