import { ConflictException, Controller, Get, NotFoundException, Param, ParseUUIDPipe, Patch, Query } from '@nestjs/common';
import { ShrimpPaymentMethod } from '../../generated/prisma/client';
import { Roles } from '../shared/decorators/roles.decorator';
import { PrismaService } from '../shared/prisma/prisma.service';
import { ShopOrderLifecycleService } from './shop-order-lifecycle.service';

const ONLINE_GATEWAY_METHODS: ShrimpPaymentMethod[] = [
  'ONLINE_PAYMENT',
  'VNPAY',
  'MOMO',
];

@Roles('ADMIN')
@Controller('admin/shop/orders')
export class AdminShopOrdersController {
  constructor(
    private readonly prisma: PrismaService,
    private readonly lifecycle: ShopOrderLifecycleService,
  ) {}

  @Get()
  list(@Query('code') code?: string) {
    const search = typeof code === 'string' ? code.trim().slice(0, 64) : '';
    return this.prisma.shrimpOrder.findMany({
      where: search ? { code: { contains: search, mode: 'insensitive' } } : undefined,
      orderBy: [{ createdAt: 'desc' }, { id: 'desc' }],
      take: 50,
    });
  }

  @Get('payment-notifications')
  paymentNotifications() {
    return this.prisma.shrimpOrder.findMany({
      where: {
        paidAt: { not: null },
        paymentMethod: { notIn: ONLINE_GATEWAY_METHODS },
      },
      orderBy: [{ paidAt: 'desc' }, { id: 'desc' }],
      select: { id: true, code: true, paidAt: true },
      take: 30,
    });
  }

  @Get('notifications')
  async notifications() {
    const [placed, paid, onlinePaid, feedback] = await Promise.all([
      this.prisma.shrimpOrder.findMany({
        where: { paymentMethod: { notIn: ONLINE_GATEWAY_METHODS } },
        orderBy: [{ createdAt: 'desc' }, { id: 'desc' }],
        select: { id: true, code: true, createdAt: true },
        take: 30,
      }),
      this.paymentNotifications(),
      this.prisma.shrimpOrder.findMany({
        where: {
          paymentMethod: { in: ONLINE_GATEWAY_METHODS },
          paidAt: { not: null },
        },
        orderBy: [{ paidAt: 'desc' }, { id: 'desc' }],
        select: { id: true, code: true, paidAt: true },
        take: 30,
      }),
      this.prisma.shrimpOrder.findMany({
        where: { deliveryRespondedAt: { not: null } },
        orderBy: [{ deliveryRespondedAt: 'desc' }, { id: 'desc' }],
        select: { id: true, code: true, deliveryResponse: true, deliveryRespondedAt: true },
        take: 30,
      }),
    ]);
    return [
      ...placed.map(({ id, code, createdAt }) => ({
        id: `placed:${id}`, orderId: id, code, type: 'placed', occurredAt: createdAt,
      })),
      ...paid.flatMap(({ id, code, paidAt }) => paidAt ? [{
        id: `paid:${id}`, orderId: id, code, type: 'paid', occurredAt: paidAt,
      }] : []),
      ...onlinePaid.flatMap(({ id, code, paidAt }) => paidAt ? [{
        id: `online-paid:${id}`, orderId: id, code, type: 'placed-and-paid', occurredAt: paidAt,
      }] : []),
      ...feedback.flatMap(({ id, code, deliveryResponse, deliveryRespondedAt }) =>
        deliveryResponse && deliveryRespondedAt ? [{
          id: `delivery:${id}`, orderId: id, code,
          type: deliveryResponse === 'RECEIVED' ? 'received' : 'unable-to-receive',
          occurredAt: deliveryRespondedAt,
        }] : []),
    ].sort((a, b) =>
      b.occurredAt.getTime() - a.occurredAt.getTime() || a.id.localeCompare(b.id),
    ).slice(0, 30);
  }

  @Get(':id')
  async detail(@Param('id', ParseUUIDPipe) id: string) {
    const order = await this.prisma.shrimpOrder.findUnique({ where: { id } });
    if (!order) throw new NotFoundException('Không tìm thấy đơn hàng.');
    return order;
  }

  @Patch(':id/confirm-payment')
  async confirmPayment(@Param('id', ParseUUIDPipe) id: string) {
    const existing = await this.detail(id);
    if (existing.closedAt) {
      throw new ConflictException('Đơn hàng đã được hủy.');
    }
    if (existing.confirmedAt) {
      return existing;
    }
    const now = new Date();
    return this.prisma.shrimpOrder.update({
      where: { id },
      data: {
        paidAt: existing.paidAt ?? now,
        confirmedAt: now,
      },
    });
  }

  @Patch(':id/close')
  async close(@Param('id', ParseUUIDPipe) id: string) {
    await this.lifecycle.closeUnpaidOrderAndRestoreStock(id, {
      reason: 'ADMIN_CLOSED',
    });
    const order = await this.detail(id);
    if (order.paidAt && !order.closedAt)
      throw new ConflictException('Đơn hàng đã thanh toán nên không thể đóng.');
    return order;
  }
}
