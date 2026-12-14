import { Type } from 'class-transformer';
import {
  ArrayMaxSize,
  ArrayMinSize,
  IsArray,
  IsBoolean,
  IsIn,
  IsInt,
  IsString,
  IsUUID,
  Matches,
  Max,
  MaxLength,
  Min,
  ValidateIf,
  ValidateNested,
} from 'class-validator';

class ShopItemDto {
  @IsString()
  @MaxLength(32)
  productId: string;

  @IsIn(['small', 'medium', 'adult'])
  size: 'small' | 'medium' | 'adult';

  @ValidateIf((_: ShopItemDto, value: unknown) => value !== undefined)
  @IsIn(['live', 'frozen'])
  condition?: 'live' | 'frozen';

  @IsInt()
  @Min(1)
  @Max(99)
  quantity: number;
}

export class ShopCartKeyDto {
  @IsString()
  @MaxLength(32)
  productId: string;

  @IsIn(['small', 'medium', 'adult'])
  size: 'small' | 'medium' | 'adult';

  @IsIn(['live', 'frozen'])
  condition: 'live' | 'frozen';
}

export class AddShopCartItemDto extends ShopCartKeyDto {
  @IsInt()
  @Min(1)
  @Max(99)
  quantity: number;
}

export class AdjustShopCartItemDto extends ShopCartKeyDto {
  @IsIn([-1, 1])
  delta: -1 | 1;
}

export class SetShopCartQuantityDto extends ShopCartKeyDto {
  @IsInt()
  @Min(0)
  @Max(99)
  quantity: number;
}

export class ChangeShopCartSizeDto extends ShopCartKeyDto {
  @IsIn(['small', 'medium', 'adult'])
  newSize: ShopCartKeyDto['size'];
}

export class ShopOrderDeliveryResponseDto {
  @IsIn(['RECEIVED', 'UNABLE_TO_RECEIVE'])
  response: 'RECEIVED' | 'UNABLE_TO_RECEIVE';

  @ValidateIf((dto: ShopOrderDeliveryResponseDto) => dto.response === 'UNABLE_TO_RECEIVE')
  @IsString()
  @Matches(/\S/, { message: 'Vui lòng nhập lý do không thể nhận hàng.' })
  @MaxLength(500)
  reason?: string;
}

export class CreateShrimpOrderDto {
  @ValidateIf((_: CreateShrimpOrderDto, value: unknown) => value !== undefined)
  @IsBoolean()
  fromCart?: boolean;

  @ValidateIf((_: CreateShrimpOrderDto, value: unknown) => value !== undefined)
  @IsString()
  @MaxLength(100)
  deliveryToken?: string;

  @ValidateIf((_: CreateShrimpOrderDto, value: unknown) => value !== undefined)
  @IsInt()
  @Min(1)
  @Max(2147483647)
  expectedTotal?: number;

  @IsUUID('4')
  requestId: string;

  @IsString()
  @Matches(/^\p{L}.*$/u, {
    message: 'Tên người nhận phải bắt đầu bằng chữ cái, không có khoảng trắng hoặc ký tự đặc biệt ở đầu.',
  })
  @MaxLength(100)
  recipient: string;

  @IsString()
  @Matches(/^0[0-9]{9}$/, {
    message: 'Số điện thoại nhận hàng phải có đúng 10 chữ số và bắt đầu bằng số 0.',
  })
  phone: string;

  @IsString()
  @Matches(/\S/)
  @MaxLength(300)
  address: string;

  @IsIn(['COD', 'BANK_TRANSFER', 'VNPAY', 'MOMO'])
  paymentMethod: 'COD' | 'BANK_TRANSFER' | 'VNPAY' | 'MOMO';

  @IsArray()
  @ArrayMinSize(1)
  @ArrayMaxSize(42)
  @ValidateNested({ each: true })
  @Type(() => ShopItemDto)
  items: ShopItemDto[];
}
