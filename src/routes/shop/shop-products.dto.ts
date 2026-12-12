import { Transform, Type } from 'class-transformer';
import {
  IsBoolean,
  IsIn,
  IsInt,
  IsString,
  Matches,
  Max,
  MaxLength,
  Min,
} from 'class-validator';

export class SaveShopProductDto {
  @IsString()
  @Matches(/\S/)
  @MaxLength(100)
  name: string;

  @IsString()
  @MaxLength(100)
  scientificName: string;

  @IsString()
  @MaxLength(3000)
  description: string;

  @IsIn(['kg', 'con'])
  unit: 'kg' | 'con';

  @Type(() => Number)
  @IsInt()
  @Min(1)
  @Max(10000000)
  smallPrice: number;

  @Type(() => Number)
  @IsInt()
  @Min(1)
  @Max(10000000)
  mediumPrice: number;

  @Type(() => Number)
  @IsInt()
  @Min(1)
  @Max(10000000)
  adultPrice: number;

  @Transform(({ value }) =>
    value === 'true' ? true : value === 'false' ? false : value,
  )
  @IsBoolean()
  isActive: boolean;
}
