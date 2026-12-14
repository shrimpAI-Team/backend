import {
  Injectable,
  Logger,
  OnModuleDestroy,
  OnModuleInit,
} from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { Prisma, ShrimpPaymentMethod } from '../../generated/prisma/client';
import { PrismaService } from '../shared/prisma/prisma.service';

const ONLINE_EXPIRING_METHODS: ShrimpPaymentMethod[] = ['VNPAY', 'MOMO'];
const DEFAULT_EXPIRE_MINUTES = 15;
const SWEEP_INTERVAL_MS = 60_000;

type OrderItemSnapshot = {
  productId?: unknown;
  quantity?: unknown;
};

function parseOrderQuantities(items: unknown): [string, number][] {
  if (!Array.isArray(items)) return [];
  const totals = new Map<string, number>();
  for (const raw of items as OrderItemSnapshot[]) {
    if (
      raw &&
      typeof raw.productId === 'string' &&
      raw.productId &&
      typeof raw.quantity === 'number' &&
      Number.isInteger(raw.quantity) &&
      raw.quantity > 0
    ) {
      totals.set(raw.productId, (totals.get(raw.productId) ?? 0) + raw.quantity);
    }
  }
  return [...totals.entries()].sort(([a], [b]) => a.localeCompare(b));
}

@Injectable()
export class ShopOrderLifecycleService
  implements OnModuleInit, OnModuleDestroy
{
  private readonly logger = new Logger(ShopOrderLifecycleService.name);
  private sweepTimer: NodeJS.Timeout | null = null;
  private sweeping = false;

  constructor(
    private readonly prisma: PrismaService,
    private readonly config: ConfigService,
  ) {}

  getOnlineOrderExpiryMs(): number {
    const raw =
      this.config.get<string>('SHOP_ONLINE_ORDER_EXPIRE_MINUTES') ??
      process.env.SHOP_ONLINE_ORDER_EXPIRE_MINUTES;
    const parsed = raw ? Number(raw) : DEFAULT_EXPIRE_MINUTES;
    const minutes =
      Number.isFinite(parsed) && parsed > 0 ? parsed : DEFAULT_EXPIRE_MINUTES;
    return Math.round(minutes * 60_000);
  }

  onModuleInit() {
    this.sweepTimer = setInterval(() => {
      void this.expireStaleOnlineOrders().catch((err) => {
        this.logger.warn(
          `Failed to sweep expired online orders: ${err instanceof Error ? err.message : String(err)}`,
        );
      });
    }, SWEEP_INTERVAL_MS);
    this.sweepTimer.unref();
  }

  onModuleDestroy() {
    if (this.sweepTimer) {
      clearInterval(this.sweepTimer);
      this.sweepTimer = null;
    }
  }

  /**
   * Atomically closes an unpaid order and restores its ordered quantities to stock.
   * Safe against concurrent IPN/return/admin/expiry calls: only the call that flips
   * `closedAt` from null to a timestamp increments product stock.
   */
  async closeUnpaidOrderAndRestoreStock(
    orderId: string,
    gatewayPayload?: Record<string, unknown>,
  ) {
    return this.prisma.$transaction(async (tx) => {
      const closed = await tx.shrimpOrder.updateMany({
        where: { id: orderId, closedAt: null, paidAt: null },
        data: {
          closedAt: new Date(),
          ...(gatewayPayload
            ? { paymentGatewayPayload: gatewayPayload as Prisma.InputJsonValue }
            : {}),
        },
      });
      if (!closed.count) return null;

      const order = await tx.shrimpOrder.findUnique({ where: { id: orderId } });
      if (!order) return null;

      for (const [productId, quantity] of parseOrderQuantities(order.items)) {
        await tx.shrimpProduct.updateMany({
          where: { id: productId },
          data: { stockQuantity: { increment: quantity } },
        });
      }
      return order;
    });
  }

  async expireStaleOnlineOrders(now = new Date()): Promise<number> {
    if (this.sweeping) return 0;
    this.sweeping = true;
    try {
      const cutoff = new Date(now.getTime() - this.getOnlineOrderExpiryMs());
      const expiredOrders = await this.prisma.shrimpOrder.findMany({
        where: {
          paymentMethod: { in: ONLINE_EXPIRING_METHODS },
          paidAt: null,
          closedAt: null,
          createdAt: { lte: cutoff },
        },
        select: { id: true, paymentMethod: true },
        take: 100,
      });

      let closedCount = 0;
      for (const order of expiredOrders) {
        const closed = await this.closeUnpaidOrderAndRestoreStock(order.id, {
          gateway: order.paymentMethod,
          reason: 'EXPIRED_15M',
          expiredAt: now.toISOString(),
        });
        if (closed) closedCount += 1;
      }
      return closedCount;
    } finally {
      this.sweeping = false;
    }
  }
}
