import { Transform, Type } from 'class-transformer';
import {
  IsBoolean,
  IsIn,
  IsInt,
  IsOptional,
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

  @IsOptional()
  @Type(() => Number)
  @IsInt()
  @Min(0)
  @Max(1000000)
  stockQuantity?: number;

  @Transform(({ value }) =>
    value === 'true' ? true : value === 'false' ? false : value,
  )
  @IsBoolean()
  isActive: boolean;

  @IsOptional()
  @Matches(/^[1-3](,[1-3]){0,2}$/)
  removeGallerySlots?: string;
}
