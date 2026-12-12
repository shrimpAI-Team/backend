import {
  BadRequestException,
  ConflictException,
  Injectable,
} from '@nestjs/common';
import { Prisma } from '../../generated/prisma/client';
import { PrismaService } from '../shared/prisma/prisma.service';
import { AddShopCartItemDto, ShopCartKeyDto } from './shop.dto';

@Injectable()
export class ShopCartService {
  constructor(private readonly prisma: PrismaService) {}

  list(userId: string) {
    return this.prisma.shrimpCartItem.findMany({
      where: { userId, product: { isActive: true } },
      select: { productId: true, size: true, condition: true, quantity: true },
      orderBy: [
        { createdAt: 'asc' },
        { productId: 'asc' },
        { size: 'asc' },
        { condition: 'asc' },
      ],
    });
  }

  async add(
    userId: string,
    { productId, size, condition, quantity }: AddShopCartItemDto,
  ) {
    const count = await this.prisma.$executeRaw`
      INSERT INTO "ShrimpCartItem" ("userId", "productId", "size", "condition", "quantity")
      SELECT ${userId}, p."id", ${size}, ${condition}, ${quantity}
      FROM "ShrimpProduct" p
      WHERE p."id" = ${productId} AND p."isActive"
      ON CONFLICT ("userId", "productId", "size", "condition")
      DO UPDATE SET "quantity" = "ShrimpCartItem"."quantity" + EXCLUDED."quantity"
      WHERE "ShrimpCartItem"."quantity" + EXCLUDED."quantity" <= 99
    `;
    if (!count) {
      const product = await this.prisma.shrimpProduct.findUnique({
        where: { id: productId },
        select: { isActive: true },
      });
      if (!product?.isActive)
        throw new BadRequestException('Sản phẩm hiện chưa mở bán.');
      throw new BadRequestException(
        'Mỗi sản phẩm, cỡ và loại đặt tối đa 99 đơn vị.',
      );
    }
    return this.list(userId);
  }

  async remove(userId: string, { productId, size, condition }: ShopCartKeyDto) {
    await this.prisma.shrimpCartItem.deleteMany({
      where: { userId, productId, size, condition },
    });
    return this.list(userId);
  }

  async consume(
    tx: Prisma.TransactionClient,
    userId: string,
    items: {
      productId: string;
      size: string;
      condition?: string;
      quantity: number;
    }[],
  ) {
    const sorted = [...items].sort((a, b) =>
      `${a.productId}/${a.size}/${a.condition}`.localeCompare(
        `${b.productId}/${b.size}/${b.condition}`,
      ),
    );
    for (const { productId, size, condition, quantity } of sorted) {
      const where = { userId, productId, size, condition: condition ?? '' };
      const updated = await tx.shrimpCartItem.updateMany({
        where: { ...where, quantity: { gte: quantity } },
        data: { quantity: { decrement: quantity } },
      });
      if (!updated.count) {
        throw new ConflictException(
          'Giỏ hàng đã thay đổi. Vui lòng kiểm tra lại trước khi đặt đơn.',
        );
      }
      await tx.shrimpCartItem.deleteMany({ where: { ...where, quantity: 0 } });
    }
  }
}
