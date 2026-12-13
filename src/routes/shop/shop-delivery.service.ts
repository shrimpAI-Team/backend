import { createHmac, timingSafeEqual } from 'node:crypto';
import {
  BadRequestException,
  ConflictException,
  HttpException,
  Injectable,
  ServiceUnavailableException,
} from '@nestjs/common';
import { PrismaService } from '../shared/prisma/prisma.service';
import {
  SaveShopDeliveryDto,
  ShopAddressSearchDto,
  ShopDeliveryQuoteDto,
} from './shop-delivery.dto';
import { defaultOriginLiveDeliveryArea, regionalShippingFee } from './shop-shipping-rates';

interface GeocodedAddress {
  placeId?: string;
  partialMatch?: boolean;
  type?: string[];
}

interface AddressPredictionResponse {
  suggestions?: {
    placePrediction?: { placeId?: string; text?: { text?: string } };
  }[];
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
const defaultDeliverySettings = {
  originAddress: '221 đường Lý Thường Kiệt, Phú Thọ, Hồ Chí Minh',
  baseFee: 0,
  feePerKm: 0,
  maxLiveKm: 120,
  updatedAt: new Date(0),
};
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

  async settings() {
    const saved = await this.prisma.shopDeliverySettings.findUnique({ where: { id: 1 } });
    return saved ?? defaultDeliverySettings;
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

  addressSearchEnabled() {
    return Boolean(process.env.SHOP_GOOGLE_PLACES_API_KEY?.trim());
  }

  async suggestAddress(dto: ShopAddressSearchDto) {
    const key = process.env.SHOP_GOOGLE_PLACES_API_KEY?.trim();
    if (!key)
      throw new ServiceUnavailableException(
        'Gợi ý địa chỉ hiện chưa được cấu hình.',
      );

    const input = normalizeAddress(dto.input);
    if (input.length < 5) return [];
    try {
      const response = await fetch(
        'https://places.googleapis.com/v1/places:autocomplete',
        {
          method: 'POST',
          signal: AbortSignal.timeout(5000),
          headers: {
            'Content-Type': 'application/json',
            'X-Goog-Api-Key': key,
            'X-Goog-FieldMask':
              'suggestions.placePrediction.placeId,suggestions.placePrediction.text.text',
          },
          body: JSON.stringify({
            input,
            includedRegionCodes: ['vn'],
            regionCode: 'vn',
            languageCode: 'vi',
          }),
        },
      );
      if (!response.ok) throw new Error('Places API request failed');
      const result = (await response.json()) as AddressPredictionResponse;
      return (result.suggestions ?? [])
        .slice(0, 5)
        .flatMap(({ placePrediction }) => {
          const placeId = placePrediction?.placeId;
          const address = placePrediction?.text?.text?.trim();
          return placeId && address && address.length <= 300
            ? [{ placeId, address }]
            : [];
        });
    } catch {
      throw new ServiceUnavailableException(
        'Chưa lấy được gợi ý địa chỉ. Bạn vẫn có thể nhập địa chỉ đầy đủ.',
      );
    }
  }

  async quote(userId: string, dto: ShopDeliveryQuoteDto) {
    const address = normalizeAddress(dto.address);
    const shippingFee = regionalShippingFee(address);
    if (shippingFee === undefined) {
      throw new BadRequestException(
        'Chưa xác định được tỉnh hoặc thành phố. Vui lòng chọn khu vực giao hàng hoặc nhập tỉnh/thành phố ở cuối địa chỉ.',
      );
    }
    const route = dto.hasLive
      ? await this.checkLiveDelivery(address).catch((error: unknown) => {
          if (!(error instanceof HttpException)) throw error;
          const details = error.getResponse();
          throw new HttpException({
            ...(typeof details === 'string' ? { message: details } : details),
            shippingFee,
          }, error.getStatus());
        })
      : undefined;
    const expiresAt = Date.now() + quoteTtlMs;
    const signature = this.sign(
      userId, address, dto.hasLive, route?.settingsVersion ?? null, shippingFee, expiresAt,
    );
    return {
      shippingFee,
      distanceMeters: route?.distanceMeters,
      destinationPlaceId: route?.destinationPlaceId,
      expiresAt,
      token: `${shippingFee}.${expiresAt}.${signature}`,
    };
  }

  private async checkLiveDelivery(address: string) {
    const settings = await this.settings();
    const key = process.env.SHOP_GOOGLE_ROUTES_API_KEY?.trim();
    if (!key) {
      // Serve the known urban zone from the default pickup point. Other
      // pickup points and uncertain destinations still require a real route.
      if (settings.originAddress === defaultDeliverySettings.originAddress) {
        const area = defaultOriginLiveDeliveryArea(address);
        if (area === 'urban-hcm' && settings.maxLiveKm >= 50) {
          return {
            distanceMeters: undefined,
            destinationPlaceId: undefined,
            settingsVersion: settings.updatedAt.getTime(),
          };
        }
        if (area === 'outside-range' && settings.maxLiveKm <= 120)
          throw new BadRequestException('Quá phạm vi giao hàng.');
      }
      throw new ServiceUnavailableException({
        code: 'LIVE_DELIVERY_VERIFICATION_UNAVAILABLE',
        message: 'Chưa thể xác minh phạm vi giao tôm sống. Vui lòng liên hệ cửa hàng.',
      });
    }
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
    const destination = route.geocodingResults?.destination;
    const distanceMeters =
      route.routes?.[0]?.distanceMeters ??
      (route.routes?.length ? 0 : undefined);
    if (
      !isPrecise(destination) ||
      distanceMeters === undefined ||
      !Number.isSafeInteger(distanceMeters) ||
      distanceMeters < 0
    ) {
      throw new BadRequestException(
        'Chưa tìm được tuyến giao. Vui lòng nhập đủ số nhà, đường, phường hoặc xã và tỉnh hoặc thành phố.',
      );
    }
    if (distanceMeters > settings.maxLiveKm * 1000) {
      throw new BadRequestException(
        'Quá phạm vi giao hàng.',
      );
    }
    return {
      distanceMeters,
      destinationPlaceId: destination?.placeId,
      settingsVersion: settings.updatedAt.getTime(),
    };
  }

  async fee(
    userId: string,
    address: string,
    hasLive: boolean,
    token: string | undefined,
  ) {
    const settings = hasLive ? await this.settings() : null;
    const destination = normalizeAddress(address);
    const expectedFee = regionalShippingFee(destination);
    const parts = token?.match(/^(\d{1,10})\.(\d{13})\.([a-f0-9]{64})$/);
    if ((!hasLive || settings) && parts && Number(parts[2]) > Date.now()) {
      const fee = Number(parts[1]);
      const signature = this.sign(
        userId,
        destination,
        hasLive,
        settings?.updatedAt.getTime() ?? null,
        fee,
        Number(parts[2]),
      );
      if (
        fee === expectedFee && timingSafeEqual(
          Buffer.from(parts[3], 'hex'),
          Buffer.from(signature, 'hex'),
        )
      )
        return fee;
    }
    throw new ConflictException({
      code: 'DELIVERY_QUOTE_REQUIRED',
      message:
        'Phí vận chuyển đang được cập nhật. Vui lòng thử đặt hàng lại.',
    });
  }

  private sign(
    userId: string,
    address: string,
    hasLive: boolean,
    settingsVersion: number | null,
    fee: number,
    expiration: number,
  ) {
    return createHmac('sha256', process.env.JWT_ACCESS_SECRET!)
      .update(
        JSON.stringify([
          'shop.delivery.v2',
          userId,
          address,
          hasLive,
          settingsVersion,
          fee,
          expiration,
        ]),
      )
      .digest('hex');
  }
}
