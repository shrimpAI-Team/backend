import {
  BadRequestException,
  ConflictException,
  Injectable,
} from '@nestjs/common';
import { Prisma } from '../../generated/prisma/client';
import { PrismaService } from '../shared/prisma/prisma.service';
import { cherryShrimpId } from './shop.catalog';
import {
  AddShopCartItemDto,
  AdjustShopCartItemDto,
  ChangeShopCartSizeDto,
  SetShopCartQuantityDto,
  ShopCartKeyDto,
} from './shop.dto';

@Injectable()
export class ShopCartService {
  constructor(private readonly prisma: PrismaService) {}

  list(userId: string) {
    return this.prisma.shrimpCartItem.findMany({
      where: {
        userId,
        product: { isActive: true },
        OR: [{ productId: { not: cherryShrimpId } }, { condition: 'live' }],
      },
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
    this.validateCondition(productId, condition);
    const count = await this.prisma.$executeRaw`
      INSERT INTO "ShrimpCartItem" ("userId", "productId", "size", "condition", "quantity")
      SELECT ${userId}, p."id", ${size}, ${condition}, ${quantity}
      FROM "ShrimpProduct" p
      WHERE p."id" = ${productId} AND p."isActive" AND p."stockQuantity" >= ${quantity}
      ON CONFLICT ("userId", "productId", "size", "condition")
      DO UPDATE SET "quantity" = "ShrimpCartItem"."quantity" + EXCLUDED."quantity"
      WHERE "ShrimpCartItem"."quantity" + EXCLUDED."quantity" <= LEAST(
        99, (SELECT "stockQuantity" FROM "ShrimpProduct" WHERE "id" = ${productId})
      )
    `;
    if (!count) {
      const product = await this.prisma.shrimpProduct.findUnique({
        where: { id: productId },
        select: { isActive: true, stockQuantity: true },
      });
      if (!product?.isActive)
        throw new BadRequestException('Sản phẩm hiện chưa mở bán.');
      throw new BadRequestException(
        product.stockQuantity === 0
          ? 'Sản phẩm đã hết hàng.'
          : 'Số lượng vượt tồn kho hoặc giới hạn 99 đơn vị.',
      );
    }
    return this.list(userId);
  }

  async adjust(
    userId: string,
    item: AdjustShopCartItemDto | SetShopCartQuantityDto,
  ) {
    const { productId, size, condition } = item;
    this.validateCondition(productId, condition);
    const key = { userId, productId, size, condition };
    const delta = 'delta' in item ? item.delta : null;
    const quantity = 'quantity' in item ? item.quantity : null;
    await this.prisma.$transaction(async (tx) => {
      const product = await tx.shrimpProduct.findUnique({
        where: { id: productId },
        select: { stockQuantity: true },
      });
      const stock = product?.stockQuantity ?? 0;
      const updated = await tx.shrimpCartItem.updateMany({
        where: {
          ...key,
          quantity:
            delta === 1
              ? { lt: Math.min(99, stock) }
              : {
                  gt: 0,
                  ...(quantity !== null && quantity > stock
                    ? { gte: quantity }
                    : {}),
                },
          product: { isActive: true },
        },
        data: { quantity: quantity ?? { increment: delta ?? 0 } },
      });
      if (!updated.count) {
        throw new ConflictException(
          'Giỏ hàng đã thay đổi hoặc số lượng vượt tồn kho hoặc giới hạn. Vui lòng kiểm tra lại.',
        );
      }
      if (delta === -1 || quantity === 0)
        await tx.shrimpCartItem.deleteMany({ where: { ...key, quantity: 0 } });
    });
    return this.list(userId);
  }

  async changeSize(
    userId: string,
    { productId, size, condition, newSize }: ChangeShopCartSizeDto,
  ) {
    this.validateCondition(productId, condition);
    if (newSize === size) return this.list(userId);
    await this.prisma.$transaction(async (tx) => {
      // Lock existing rows in a stable order before a move or merge.
      const items = await tx.$queryRaw<
        { size: string; quantity: number; createdAt: Date }[]
      >`
        SELECT c."size", c."quantity", c."createdAt"
        FROM "ShrimpCartItem" c
        JOIN "ShrimpProduct" p ON p."id" = c."productId" AND p."isActive" AND p."stockQuantity" > 0
        WHERE c."userId" = ${userId} AND c."productId" = ${productId}
          AND c."condition" = ${condition} AND c."size" IN (${size}, ${newSize})
        ORDER BY c."size"
        FOR UPDATE OF c
      `;
      const source = items.find((item) => item.size === size);
      if (!source)
        throw new ConflictException('Món này đã thay đổi trong giỏ hàng.');
      const merged = await tx.$executeRaw`
        INSERT INTO "ShrimpCartItem" ("userId", "productId", "size", "condition", "quantity", "createdAt")
        VALUES (${userId}, ${productId}, ${newSize}, ${condition}, ${source.quantity}, ${source.createdAt})
        ON CONFLICT ("userId", "productId", "size", "condition")
        DO UPDATE SET "quantity" = "ShrimpCartItem"."quantity" + EXCLUDED."quantity"
        WHERE "ShrimpCartItem"."quantity" + EXCLUDED."quantity" <= 99
      `;
      if (!merged)
        throw new ConflictException('Cỡ đã chọn sẽ vượt 99 đơn vị khi gộp.');
      await tx.shrimpCartItem.delete({
        where: {
          userId_productId_size_condition: {
            userId,
            productId,
            size,
            condition,
          },
        },
      });
    });
    return this.list(userId);
  }

  private validateCondition(productId: string, condition: string) {
    if (productId === cherryShrimpId && condition !== 'live')
      throw new BadRequestException('Tép cảnh Cherry chỉ bán loại sống.');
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
