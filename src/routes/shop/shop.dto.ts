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
  @Matches(/\S/)
  @MaxLength(100)
  recipient: string;

  @IsString()
  @Matches(/^(0\d{9}|\+84\d{9})$/, {
    message: 'Số điện thoại nhận hàng không hợp lệ.',
  })
  phone: string;

  @IsString()
  @Matches(/\S/)
  @MaxLength(300)
  address: string;

  @IsIn(['COD', 'BANK_TRANSFER'])
  paymentMethod: 'COD' | 'BANK_TRANSFER';

  @IsArray()
  @ArrayMinSize(1)
  @ArrayMaxSize(42)
  @ValidateNested({ each: true })
  @Type(() => ShopItemDto)
  items: ShopItemDto[];
}
