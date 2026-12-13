export const sizes = ['small', 'medium', 'adult'] as const;
export const cherryShrimpId = 'tep_kieng';

function product(
  id: string,
  name: string,
  scientificName: string,
  description: string,
  image: string,
  unit: 'kg' | 'con',
  [smallPrice, mediumPrice, adultPrice]: readonly [number, number, number],
) {
  return {
    id,
    name,
    scientificName,
    description,
    image,
    unit,
    smallPrice,
    mediumPrice,
    adultPrice,
  };
}

export const initialShrimpProducts = [
  product(
    'the_chan_trang',
    'Tôm thẻ chân trắng',
    'Litopenaeus vannamei',
    'Tôm thẻ chân trắng là loài tôm biển nhiệt đới được nuôi phổ biến tại Việt Nam.',
    '/shrimp_sample.jpg',
    'kg',
    [110000, 145000, 185000],
  ),
  product(
    'tom_su',
    'Tôm sú',
    'Penaeus monodon',
    'Tôm sú là loài tôm biển có hoa văn sọc đặc trưng trên các đốt bụng.',
    '/products/tom_su.jpg',
    'kg',
    [175000, 235000, 315000],
  ),
  product(
    'tom_cang_xanh',
    'Tôm càng xanh',
    'Macrobrachium rosenbergii',
    'Tôm càng xanh là loài tôm nước ngọt cỡ lớn, nổi bật với đôi càng dài.',
    '/products/tom_cang_xanh.jpg',
    'kg',
    [160000, 220000, 290000],
  ),
  product(
    'tom_hum',
    'Tôm hùm',
    'Panulirus spp.',
    'Nhóm tôm hùm biển trong dự án đại diện cho các loài thuộc chi Panulirus. Ảnh minh họa là tôm hùm bông.',
    '/products/tom_hum.jpg',
    'kg',
    [550000, 850000, 1250000],
  ),
  product(
    'tom_tit',
    'Tôm tít (Bề bề)',
    'Stomatopoda',
    'Tôm tít, còn gọi là bề bề, là tên thường dùng cho các loài giáp xác thuộc bộ Stomatopoda.',
    '/products/tom_tit.jpg',
    'kg',
    [140000, 225000, 320000],
  ),
  product(
    'tom_dat',
    'Tôm đất',
    'Metapenaeus spp.',
    'Tôm đất là tên dùng cho nhóm Metapenaeus trong dự án. Ảnh minh họa là mẫu Metapenaeus ensis.',
    '/products/tom_dat.jpg',
    'kg',
    [110000, 160000, 215000],
  ),
  product(
    cherryShrimpId,
    'Tép cảnh (Cherry Shrimp)',
    'Neocaridina davidi',
    'Tép cảnh Cherry là dạng màu đỏ của Neocaridina davidi, một loài tép nước ngọt cỡ nhỏ thường gặp trong bể thủy sinh.',
    '/products/tep_kieng.jpg',
    'con',
    [8000, 12000, 18000],
  ),
];
