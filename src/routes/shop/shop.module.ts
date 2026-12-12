import { randomBytes } from 'node:crypto';
import {
  BadRequestException,
  Body,
  ConflictException,
  Controller,
  Delete,
  Get,
  Module,
  Param,
  Patch,
  Post,
  Put,
  UploadedFile,
  UseInterceptors,
} from '@nestjs/common';
import { FileInterceptor } from '@nestjs/platform-express';
import { Prisma } from '../../generated/prisma/client';
import { CurrentUser } from '../shared/decorators/current-user.decorator';
import { Public } from '../shared/decorators/public.decorator';
import { Roles } from '../shared/decorators/roles.decorator';
import { PrismaModule } from '../shared/prisma/prisma.module';
import { PrismaService } from '../shared/prisma/prisma.service';
import { SaveShopProductDto } from './shop-products.dto';
import {
  ShopProductsService,
  type ShopImageUpload,
} from './shop-products.service';
import {
  AddShopCartItemDto,
  CreateShrimpOrderDto,
  ShopCartKeyDto,
} from './shop.dto';
import { ShopCartService } from './shop-cart.service';
import { SaveShopDeliveryDto, ShopDeliveryQuoteDto } from './shop-delivery.dto';
import { ShopDeliveryService } from './shop-delivery.service';

function getBankAccount() {
  const bank = process.env.SHOP_BANK_NAME?.trim();
  const number = process.env.SHOP_BANK_ACCOUNT?.trim();
  const holder = process.env.SHOP_BANK_HOLDER?.trim();
  return bank && number && holder ? { bank, number, holder } : null;
}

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
    };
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
    FileInterceptor('image', { limits: { fileSize: 3 * 1024 * 1024 } }),
  )
  create(
    @Body() dto: SaveShopProductDto,
    @UploadedFile() image?: ShopImageUpload,
  ) {
    return this.stock.save(dto, image);
  }

  @Patch(':id')
  @UseInterceptors(
    FileInterceptor('image', { limits: { fileSize: 3 * 1024 * 1024 } }),
  )
  update(
    @Param('id') id: string,
    @Body() dto: SaveShopProductDto,
    @UploadedFile() image?: ShopImageUpload,
  ) {
    return this.stock.save(dto, image, id);
  }
}

@Module({
  imports: [PrismaModule],
  controllers: [
    ShrimpShopController,
    AdminShopProductsController,
    AdminShopDeliveryController,
  ],
  providers: [ShopProductsService, ShopDeliveryService, ShopCartService],
})
export class ShrimpShopModule {}
