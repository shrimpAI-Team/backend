import { randomBytes } from 'node:crypto';
import {
  BadRequestException,
  Body,
  ConflictException,
  Controller,
  Delete,
  Get,
  Module,
  NotFoundException,
  Param,
  ParseIntPipe,
  ParseUUIDPipe,
  Patch,
  Post,
  Put,
  UploadedFiles,
  UseInterceptors,
} from '@nestjs/common';
import { FileFieldsInterceptor } from '@nestjs/platform-express';
import { Prisma } from '../../generated/prisma/client';
import { CurrentUser } from '../shared/decorators/current-user.decorator';
import { Public } from '../shared/decorators/public.decorator';
import { Roles } from '../shared/decorators/roles.decorator';
import { PrismaModule } from '../shared/prisma/prisma.module';
import { PrismaService } from '../shared/prisma/prisma.service';
import { SaveShopProductDto } from './shop-products.dto';
import {
  gallerySlots,
  ShopProductsService,
  type ShopImageUpload,
} from './shop-products.service';
import {
  AddShopCartItemDto,
  AdjustShopCartItemDto,
  ChangeShopCartSizeDto,
  SetShopCartQuantityDto,
  CreateShrimpOrderDto,
  ShopCartKeyDto,
  ShopOrderDeliveryResponseDto,
} from './shop.dto';
import { ShopCartService } from './shop-cart.service';
import {
  SaveShopDeliveryDto,
  ShopAddressSearchDto,
  ShopDeliveryQuoteDto,
} from './shop-delivery.dto';
import { ShopDeliveryService } from './shop-delivery.service';
import { cherryShrimpId } from './shop.catalog';
import { AdminShopOrdersController } from './shop-orders.controller';

function getBankAccount() {
  const bank = process.env.SHOP_BANK_NAME?.trim();
  const number = process.env.SHOP_BANK_ACCOUNT?.trim();
  const holder = process.env.SHOP_BANK_HOLDER?.trim();
  return bank && number && holder ? { bank, number, holder } : null;
}

const productPhotoFields = [
  { name: 'image', maxCount: 1 },
  ...gallerySlots.map((slot) => ({ name: `gallery${slot}`, maxCount: 1 })),
];
const productPhotoLimits = {
  limits: { fileSize: 3 * 1024 * 1024, files: 4, fields: 10 },
};

@Controller('shrimp-shop')
class ShrimpShopController {
  constructor(
    private readonly prisma: PrismaService,
    private readonly stock: ShopProductsService,
    private readonly delivery: ShopDeliveryService,
    private readonly cart: ShopCartService,
  ) {}

  @Get('products')
  async products() {
    return {
      products: await this.stock.list(),
      bankTransferAvailable: Boolean(getBankAccount()),
      maxLiveKm: (await this.delivery.settings())?.maxLiveKm ?? null,
      addressSearchEnabled: this.delivery.addressSearchEnabled(),
    };
  }

  @Get('store-address')
  async storeAddress() {
    const { originAddress } = await this.delivery.settings();
    return { address: originAddress };
  }

  @Post('address-suggestions')
  addressSuggestions(@Body() dto: ShopAddressSearchDto) {
    return this.delivery.suggestAddress(dto);
  }

  @Post('delivery-quote')
  quote(@CurrentUser('id') userId: string, @Body() dto: ShopDeliveryQuoteDto) {
    return this.delivery.quote(userId, dto);
  }

  @Public()
  @Get('images/:id')
  image(@Param('id') id: string) {
    return this.stock.image(id);
  }

  @Public()
  @Get('images/:id/:slot')
  galleryImage(
    @Param('id') id: string,
    @Param('slot', ParseIntPipe) slot: number,
  ) {
    return this.stock.image(id, slot);
  }

  @Get('cart')
  cartItems(@CurrentUser('id') userId: string) {
    return this.cart.list(userId);
  }

  @Post('cart')
  addCartItem(
    @CurrentUser('id') userId: string,
    @Body() item: AddShopCartItemDto,
  ) {
    return this.cart.add(userId, item);
  }

  @Patch('cart')
  adjustCartItem(
    @CurrentUser('id') userId: string,
    @Body() item: AdjustShopCartItemDto,
  ) {
    return this.cart.adjust(userId, item);
  }

  @Put('cart')
  setCartQuantity(
    @CurrentUser('id') userId: string,
    @Body() item: SetShopCartQuantityDto,
  ) {
    return this.cart.adjust(userId, item);
  }

  @Patch('cart/size')
  changeCartSize(
    @CurrentUser('id') userId: string,
    @Body() item: ChangeShopCartSizeDto,
  ) {
    return this.cart.changeSize(userId, item);
  }

  @Delete('cart/:productId/:size/:condition')
  removeCartItem(
    @CurrentUser('id') userId: string,
    @Param() item: ShopCartKeyDto,
  ) {
    return this.cart.remove(userId, item);
  }

  @Get('orders')
  orders(@CurrentUser('id') userId: string) {
    return this.prisma.shrimpOrder.findMany({
      where: { userId },
      orderBy: { createdAt: 'desc' },
      take: 30,
    });
  }

  @Patch('orders/:id/delivery-response')
  async deliveryResponse(
    @CurrentUser('id') userId: string,
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: ShopOrderDeliveryResponseDto,
  ) {
    const reason = dto.response === 'UNABLE_TO_RECEIVE' ? dto.reason!.trim() : null;
    const where = { id, userId };
    const { count } = await this.prisma.shrimpOrder.updateMany({
      where: { ...where, closedAt: null, deliveryResponse: null },
      data: {
        deliveryResponse: dto.response,
        deliveryReason: reason,
        deliveryRespondedAt: new Date(),
      },
    });
    const order = await this.prisma.shrimpOrder.findFirst({ where });
    if (!order) throw new NotFoundException('Không tìm thấy đơn hàng.');
    if (!count && (order.deliveryResponse !== dto.response || order.deliveryReason !== reason)) {
      throw new ConflictException(order.closedAt ? 'Đơn hàng của bạn đã được hủy.' : 'Bạn đã gửi phản hồi cho đơn hàng này.');
    }
    return order;
  }

  @Post('orders')
  async createOrder(
    @CurrentUser('id') userId: string,
    @Body() dto: CreateShrimpOrderDto,
  ) {
    const key = { userId_requestId: { userId, requestId: dto.requestId } };
    const existing = await this.prisma.shrimpOrder.findUnique({ where: key });
    if (existing) return existing;

    const bankAccount =
      dto.paymentMethod === 'BANK_TRANSFER' ? getBankAccount() : null;
    if (dto.paymentMethod === 'BANK_TRANSFER' && !bankAccount) {
      throw new BadRequestException('Chuyển khoản hiện chưa khả dụng.');
    }
    const seen = new Set<string>();
    const products = new Map(
      (
        await this.stock.list(
          false,
          dto.items.map(({ productId }) => productId),
        )
      ).map((product) => [product.id, product]),
    );
    const items = dto.items.map(({ productId, size, condition, quantity }) => {
      if (productId === cherryShrimpId && condition !== 'live')
        throw new BadRequestException('Tép cảnh Cherry chỉ bán loại sống.');
      const product = products.get(productId);
      const variant = product?.variants.find((entry) => entry.size === size);
      if (!product || !variant) {
        const message = 'Sản phẩm hoặc cỡ đã chọn không đặt mua được.';
        if (dto.expectedTotal !== undefined)
          throw new ConflictException(message);
        throw new BadRequestException(message);
      }
      const sku = `${productId}/${size}/${condition ?? ''}`;
      if (seen.has(sku))
        throw new BadRequestException(
          'Sản phẩm, cỡ và loại bị trùng trong giỏ.',
        );
      seen.add(sku);
      return {
        productId,
        size,
        ...(condition ? { condition } : {}),
        quantity,
        name: product.name,
        image: product.image,
        unit: product.unit,
        unitPrice: variant.price,
      };
    });
    const shippingFee = await this.delivery.fee(
      userId,
      dto.address,
      items.some(({ condition }) => condition === 'live'),
      dto.deliveryToken,
    );
    const total =
      shippingFee +
      items.reduce((sum, item) => sum + item.quantity * item.unitPrice, 0);
    if (total > 2147483647)
      throw new BadRequestException(
        'Tổng tiền vượt giới hạn của một đơn hàng.',
      );
    if (dto.expectedTotal !== undefined && dto.expectedTotal !== total) {
      throw new ConflictException(
        'Giá sản phẩm đã thay đổi. Vui lòng kiểm tra lại tổng tiền trong giỏ.',
      );
    }

    const orderedQuantities = new Map<string, number>();
    for (const { productId, quantity } of items) {
      orderedQuantities.set(
        productId,
        (orderedQuantities.get(productId) ?? 0) + quantity,
      );
    }

    const order = {
      code: `TOM${randomBytes(8).toString('hex').toUpperCase()}`,
      requestId: dto.requestId,
      userId,
      recipient: dto.recipient.trim(),
      phone: dto.phone,
      address: dto.address.trim(),
      paymentMethod: dto.paymentMethod,
      ...(bankAccount ? { bankAccount } : {}),
      items,
      shippingFee,
      total,
    };
    try {
      return await this.prisma.$transaction(async (tx) => {
        const created = await tx.shrimpOrder.create({ data: order });
        for (const [productId, quantity] of [...orderedQuantities].sort(
          ([a], [b]) => a.localeCompare(b),
        )) {
          const result = await tx.shrimpProduct.updateMany({
            where: {
              id: productId,
              isActive: true,
              stockQuantity: { gte: quantity },
            },
            data: { stockQuantity: { decrement: quantity } },
          });
          if (!result.count) {
            throw new ConflictException(
              `${products.get(productId)?.name} không còn đủ hàng. Vui lòng kiểm tra lại giỏ.`,
            );
          }
        }
        if (dto.fromCart) await this.cart.consume(tx, userId, items);
        return created;
      });
    } catch (error) {
      if (
        error instanceof Prisma.PrismaClientKnownRequestError &&
        error.code === 'P2002'
      ) {
        const saved = await this.prisma.shrimpOrder.findUnique({ where: key });
        if (saved) return saved;
      }
      throw error;
    }
  }
}

@Roles('ADMIN')
@Controller('admin/shop/delivery')
class AdminShopDeliveryController {
  constructor(private readonly delivery: ShopDeliveryService) {}

  @Get()
  settings() {
    return this.delivery.adminSettings();
  }

  @Put()
  save(@Body() dto: SaveShopDeliveryDto) {
    return this.delivery.save(dto);
  }
}

@Roles('ADMIN')
@Controller('admin/shop/products')
class AdminShopProductsController {
  constructor(private readonly stock: ShopProductsService) {}

  @Get()
  list() {
    return this.stock.list(true);
  }

  @Post()
  @UseInterceptors(
    FileFieldsInterceptor(productPhotoFields, productPhotoLimits),
  )
  create(
    @Body() dto: SaveShopProductDto,
    @UploadedFiles() files?: Record<string, ShopImageUpload[]>,
  ) {
    return this.stock.save(dto, files);
  }

  @Patch(':id')
  @UseInterceptors(
    FileFieldsInterceptor(productPhotoFields, productPhotoLimits),
  )
  update(
    @Param('id') id: string,
    @Body() dto: SaveShopProductDto,
    @UploadedFiles() files?: Record<string, ShopImageUpload[]>,
  ) {
    return this.stock.save(dto, files, id);
  }
}

@Module({
  imports: [PrismaModule],
  controllers: [
    ShrimpShopController,
    AdminShopProductsController,
    AdminShopDeliveryController,
    AdminShopOrdersController,
  ],
  providers: [ShopProductsService, ShopDeliveryService, ShopCartService],
})
export class ShrimpShopModule {}
