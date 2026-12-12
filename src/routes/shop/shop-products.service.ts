import { randomBytes } from 'node:crypto';
import {
  BadRequestException,
  Injectable,
  NotFoundException,
  OnModuleInit,
  StreamableFile,
} from '@nestjs/common';
import { Prisma } from '../../generated/prisma/client';
import { PrismaService } from '../shared/prisma/prisma.service';
import { initialShrimpProducts, sizes } from './shop.catalog';
import { SaveShopProductDto } from './shop-products.dto';

const productSelect = {
  id: true,
  name: true,
  scientificName: true,
  description: true,
  unit: true,
  smallPrice: true,
  mediumPrice: true,
  adultPrice: true,
  isActive: true,
  image: true,
  imageMime: true,
  updatedAt: true,
} satisfies Prisma.ShrimpProductSelect;

type ProductRow = Prisma.ShrimpProductGetPayload<{
  select: typeof productSelect;
}>;

function toProduct(row: ProductRow) {
  const {
    imageMime,
    image,
    smallPrice,
    mediumPrice,
    adultPrice,
    updatedAt,
    ...product
  } = row;
  const prices = [smallPrice, mediumPrice, adultPrice];
  return {
    ...product,
    image: imageMime
      ? `/shrimp-shop/images/${row.id}?v=${updatedAt.getTime()}`
      : image,
    variants: sizes.map((size, index) => ({ size, price: prices[index] })),
  };
}

function slug(value: string) {
  return value
    .toLowerCase()
    .replace(/đ/g, 'd')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_|_$/g, '');
}

export interface ShopImageUpload {
  buffer: Buffer;
  mimetype: string;
}

function uploadedImage(file?: ShopImageUpload) {
  if (!file) return {};
  const { buffer } = file;
  const isJpeg = buffer.subarray(0, 3).equals(Buffer.from([0xff, 0xd8, 0xff]));
  const isPng = buffer
    .subarray(0, 8)
    .equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]));
  const isWebp =
    buffer.toString('ascii', 0, 4) === 'RIFF' &&
    buffer.toString('ascii', 8, 12) === 'WEBP';
  const imageMime = isJpeg
    ? 'image/jpeg'
    : isPng
      ? 'image/png'
      : isWebp
        ? 'image/webp'
        : null;
  if (!imageMime || file.mimetype !== imageMime) {
    throw new BadRequestException('Chọn ảnh JPG, PNG hoặc WebP hợp lệ.');
  }
  return { imageData: Uint8Array.from(buffer), imageMime };
}

@Injectable()
export class ShopProductsService implements OnModuleInit {
  constructor(private readonly prisma: PrismaService) {}

  async onModuleInit() {
    await this.prisma.shrimpProduct.createMany({
      data: initialShrimpProducts,
      skipDuplicates: true,
    });
  }

  async list(includeHidden = false, ids?: string[]) {
    const rows = await this.prisma.shrimpProduct.findMany({
      where: {
        ...(includeHidden ? {} : { isActive: true }),
        ...(ids ? { id: { in: ids } } : {}),
      },
      select: productSelect,
      orderBy: [{ createdAt: 'asc' }, { id: 'asc' }],
    });
    return rows.map(toProduct);
  }

  async save(dto: SaveShopProductDto, file?: ShopImageUpload, id?: string) {
    const name = dto.name.trim();
    const scientificName = dto.scientificName.trim();
    const normalized = slug(`${name} ${scientificName}`);
    if (
      /(^|_)(tom_hum_dat|procambarus_clarkii|crawfish|crayfish)(_|$)/.test(
        normalized,
      )
    ) {
      throw new BadRequestException(
        'Tôm hùm đất không được mở bán trong cửa hàng.',
      );
    }
    const data = {
      ...dto,
      name,
      scientificName,
      description: dto.description.trim(),
      ...uploadedImage(file),
    };
    try {
      const row = id
        ? await this.prisma.shrimpProduct.update({
            where: { id },
            data,
            select: productSelect,
          })
        : await this.prisma.shrimpProduct.create({
            data: {
              ...data,
              id: `${slug(name).slice(0, 22) || 'tom'}_${randomBytes(4).toString('hex')}`,
            },
            select: productSelect,
          });
      return toProduct(row);
    } catch (error) {
      if (
        error instanceof Prisma.PrismaClientKnownRequestError &&
        error.code === 'P2025'
      ) {
        throw new NotFoundException('Không tìm thấy sản phẩm.');
      }
      throw error;
    }
  }

  async image(id: string) {
    const product = await this.prisma.shrimpProduct.findUnique({
      where: { id },
      select: { imageData: true, imageMime: true },
    });
    if (!product?.imageData || !product.imageMime) {
      throw new NotFoundException('Không tìm thấy ảnh sản phẩm.');
    }
    return new StreamableFile(product.imageData, { type: product.imageMime });
  }
}
