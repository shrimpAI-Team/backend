import {
  IsBoolean,
  IsInt,
  IsString,
  Length,
  Matches,
  Max,
  Min,
} from 'class-validator';

export class ShopAddressSearchDto {
  @IsString()
  @Length(5, 300)
  @Matches(/\S/)
  input: string;
}

export class ShopDeliveryQuoteDto {
  @IsString()
  @Matches(/\S/)
  @Length(8, 300)
  address: string;

  @IsBoolean()
  hasLive: boolean;
}

export class SaveShopDeliveryDto {
  @IsString()
  @Matches(/\S/)
  @Length(8, 300)
  originAddress: string;

  @IsInt()
  @Min(0)
  @Max(10000000)
  baseFee: number;

  @IsInt()
  @Min(0)
  @Max(100000)
  feePerKm: number;

  @IsInt()
  @Min(50)
  @Max(120)
  maxLiveKm: number;
}
