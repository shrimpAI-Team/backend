import { createHmac, timingSafeEqual } from 'node:crypto';
import {
  BadRequestException,
  ConflictException,
  Injectable,
  ServiceUnavailableException,
} from '@nestjs/common';
import { PrismaService } from '../shared/prisma/prisma.service';
import { SaveShopDeliveryDto, ShopDeliveryQuoteDto } from './shop-delivery.dto';

interface GeocodedAddress {
  placeId?: string;
  partialMatch?: boolean;
  type?: string[];
}

interface RouteResponse {
  routes?: { distanceMeters?: number }[];
  geocodingResults?: {
    origin?: GeocodedAddress;
    destination?: GeocodedAddress;
  };
}

const exactAddressTypes = [
  'street_address',
  'premise',
  'subpremise',
  'establishment',
  'point_of_interest',
  'plus_code',
];
const quoteTtlMs = 10 * 60 * 1000;
const normalizeAddress = (address: string) =>
  address.trim().replace(/\s+/g, ' ');

function isPrecise(address: GeocodedAddress | undefined) {
  return (
    address?.placeId &&
    !address.partialMatch &&
    address.type?.some((type) => exactAddressTypes.includes(type))
  );
}

@Injectable()
export class ShopDeliveryService {
  constructor(private readonly prisma: PrismaService) {}

  settings() {
    return this.prisma.shopDeliverySettings.findUnique({ where: { id: 1 } });
  }

  async adminSettings() {
    return {
      settings: await this.settings(),
      routingConfigured: Boolean(
        process.env.SHOP_GOOGLE_ROUTES_API_KEY?.trim(),
      ),
    };
  }

  save(dto: SaveShopDeliveryDto) {
    const data = { ...dto, originAddress: normalizeAddress(dto.originAddress) };
    return this.prisma.shopDeliverySettings.upsert({
      where: { id: 1 },
      create: { id: 1, ...data },
      update: data,
    });
  }

  async quote(userId: string, dto: ShopDeliveryQuoteDto) {
    const settings = await this.settings();
    const key = process.env.SHOP_GOOGLE_ROUTES_API_KEY?.trim();
    if (!settings || !key) {
      throw new ServiceUnavailableException(
        'Cửa hàng chưa cấu hình tính phí giao hàng.',
      );
    }
    const address = normalizeAddress(dto.address);
    let response: Response;
    try {
      response = await fetch(
        'https://routes.googleapis.com/directions/v2:computeRoutes',
        {
          method: 'POST',
          signal: AbortSignal.timeout(8000),
          headers: {
            'Content-Type': 'application/json',
            'X-Goog-Api-Key': key,
            'X-Goog-FieldMask':
              'routes.distanceMeters,geocodingResults.origin,geocodingResults.destination',
          },
          body: JSON.stringify({
            origin: { address: settings.originAddress },
            destination: { address },
            travelMode: 'DRIVE',
            regionCode: 'VN',
          }),
        },
      );
    } catch {
      throw new ServiceUnavailableException(
        'Chưa kết nối được dịch vụ tính đường giao hàng. Vui lòng thử lại.',
      );
    }
    if (!response.ok) {
      throw new ServiceUnavailableException(
        'Dịch vụ tính đường giao hàng chưa khả dụng.',
      );
    }
    const route = (await response.json()) as RouteResponse;
    if (!isPrecise(route.geocodingResults?.origin)) {
      throw new ServiceUnavailableException(
        'Chưa xác định được điểm gửi của cửa hàng.',
      );
    }
    const distanceMeters =
      route.routes?.[0]?.distanceMeters ??
      (route.routes?.length ? 0 : undefined);
    if (
      !isPrecise(route.geocodingResults?.destination) ||
      distanceMeters === undefined ||
      !Number.isSafeInteger(distanceMeters) ||
      distanceMeters < 0
    ) {
      throw new BadRequestException(
        'Chưa tìm được tuyến giao. Vui lòng nhập đủ số nhà, đường, phường hoặc xã và tỉnh hoặc thành phố.',
      );
    }
    if (dto.hasLive && distanceMeters > settings.maxLiveKm * 1000) {
      throw new BadRequestException(
        `Địa chỉ này vượt giới hạn giao tôm sống ${settings.maxLiveKm} km theo đường bộ.`,
      );
    }
    const shippingFee =
      settings.baseFee + Math.ceil(distanceMeters / 1000) * settings.feePerKm;
    if (shippingFee > 2147483647)
      throw new BadRequestException(
        'Phí giao hàng vượt giới hạn của một đơn hàng.',
      );
    const expiresAt = Date.now() + quoteTtlMs;
    const signature = this.sign(
      userId,
      address,
      dto.hasLive,
      settings.updatedAt,
      shippingFee,
      expiresAt,
    );
    return {
      shippingFee,
      distanceMeters,
      expiresAt,
      token: `${shippingFee}.${expiresAt}.${signature}`,
    };
  }

  async fee(
    userId: string,
    address: string,
    hasLive: boolean,
    token: string | undefined,
  ) {
    const settings = await this.settings();
    const parts = token?.match(/^(\d{1,10})\.(\d{13})\.([a-f0-9]{64})$/);
    if (settings && parts && Number(parts[2]) > Date.now()) {
      const fee = Number(parts[1]);
      const signature = this.sign(
        userId,
        normalizeAddress(address),
        hasLive,
        settings.updatedAt,
        fee,
        Number(parts[2]),
      );
      if (
        timingSafeEqual(
          Buffer.from(parts[3], 'hex'),
          Buffer.from(signature, 'hex'),
        )
      )
        return fee;
    }
    throw new ConflictException({
      code: 'DELIVERY_QUOTE_REQUIRED',
      message:
        'Vui lòng tính lại phí giao hàng cho địa chỉ và loại tôm đã chọn.',
    });
  }

  private sign(
    userId: string,
    address: string,
    hasLive: boolean,
    updatedAt: Date,
    fee: number,
    expiration: number,
  ) {
    return createHmac('sha256', process.env.JWT_ACCESS_SECRET!)
      .update(
        JSON.stringify([
          'shop.delivery.v1',
          userId,
          address,
          hasLive,
          updatedAt.getTime(),
          fee,
          expiration,
        ]),
      )
      .digest('hex');
  }
}
