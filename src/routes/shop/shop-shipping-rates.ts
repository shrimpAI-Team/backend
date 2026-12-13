const remoteProvinces = new Set([
  'cao bang', 'dien bien', 'ha giang', 'lai chau', 'lao cai', 'son la',
]);
const northernProvinces = new Set([
  'bac giang', 'bac kan', 'bac ninh', 'ha nam', 'ha noi', 'hai duong',
  'hai phong', 'hoa binh', 'hung yen', 'lang son', 'nam dinh', 'ninh binh',
  'phu tho', 'quang ninh', 'thai binh', 'thai nguyen', 'tuyen quang',
  'vinh phuc', 'yen bai',
]);
const centralAndSouthernProvinces = new Set([
  'an giang', 'ba ria - vung tau', 'bac lieu', 'ben tre', 'binh dinh',
  'binh duong', 'binh phuoc', 'binh thuan', 'ca mau', 'can tho', 'da nang',
  'dak lak', 'dak nong', 'dong nai', 'dong thap', 'gia lai', 'ha tinh',
  'hau giang', 'hue', 'khanh hoa', 'kien giang', 'kon tum', 'lam dong',
  'long an', 'nghe an', 'ninh thuan', 'phu yen', 'quang binh', 'quang nam',
  'quang ngai', 'quang tri', 'soc trang', 'tay ninh', 'thanh hoa',
  'thua thien hue', 'tien giang', 'tra vinh', 'vinh long',
]);
const distantCentralProvinces = new Set([
  'binh dinh', 'da nang', 'dak lak', 'gia lai', 'ha tinh', 'hue',
  'khanh hoa', 'kon tum', 'nghe an', 'ninh thuan', 'phu yen',
  'quang binh', 'quang nam', 'quang ngai', 'quang tri', 'thanh hoa',
  'thua thien hue',
]);

const urbanDistricts = new Set([
  'quan 1', 'quan 3', 'quan 4', 'quan 5', 'quan 6', 'quan 7', 'quan 8',
  'quan 10', 'quan 11', 'quan 12', 'quan binh tan', 'quan binh thanh',
  'quan go vap', 'quan phu nhuan', 'quan tan binh', 'quan tan phu',
  'thanh pho thu duc', 'quan 2', 'quan 9', 'quan thu duc',
]);

const urbanWards = new Set([
  'an dong', 'an hoi dong', 'an hoi tay', 'an khanh', 'an lac', 'an nhon',
  'an phu dong', 'ban co', 'bay hien', 'ben thanh', 'binh dong',
  'binh hung hoa', 'binh loi trung', 'binh phu', 'binh quoi', 'binh tan',
  'binh tay', 'binh thanh', 'binh thoi', 'binh tien', 'binh tri dong',
  'binh trung', 'cat lai', 'cau kieu', 'cau ong lanh', 'chanh hung',
  'cho lon', 'cho quan', 'dien hong', 'dong hung thuan', 'duc nhuan',
  'gia dinh', 'go vap', 'hanh thong', 'hiep binh', 'hoa binh', 'hoa hung',
  'khanh hoi', 'linh xuan', 'long binh', 'long phuoc', 'long truong',
  'minh phung', 'nhieu loc', 'phu dinh', 'phu lam', 'phu nhuan',
  'phu thanh', 'phu tho', 'phu tho hoa', 'phu thuan', 'phuoc long',
  'sai gon', 'tam binh', 'tang nhon phu', 'tan binh', 'tan dinh',
  'tan hung', 'tan my', 'tan phu', 'tan son', 'tan son hoa',
  'tan son nhat', 'tan son nhi', 'tan tao', 'tan thanh', 'tan thoi hiep',
  'tan thuan', 'tay thanh', 'thanh my tay', 'thong tay hoi', 'thoi an',
  'thu duc', 'trung my tay', 'vinh hoi', 'vuon lai', 'xom chieu', 'xuan hoa',
]);

function deliveryArea(address: string) {
  const parts = address.toLowerCase().normalize('NFD')
    .replace(/\p{M}/gu, '').replace(/đ/g, 'd').split(',')
    .map((part) => part.trim()).filter(Boolean);
  if (['viet nam', 'vietnam', 'vn'].includes(parts.at(-1) ?? '')) parts.pop();

  const province = parts.at(-1)?.replace(/^(tinh |thanh pho |tp\.?\s*)/, '');
  return { province, locality: parts.at(-2) ?? '' };
}

export function defaultOriginLiveDeliveryArea(address: string) {
  const { province, locality } = deliveryArea(address);
  if (province && (northernProvinces.has(province) || remoteProvinces.has(province) ||
    distantCentralProvinces.has(province)))
    return 'outside-range';
  if (province && ['ho chi minh', 'hcm', 'sai gon'].includes(province) &&
    (urbanDistricts.has(locality) ||
      (locality.startsWith('phuong ') && urbanWards.has(locality.slice(7))))) {
    return 'urban-hcm';
  }
}

export function regionalShippingFee(address: string): number | undefined {
  const { province, locality } = deliveryArea(address);
  if (!province) return;
  if (locality.startsWith('dac khu ') || locality === 'huyen con dao') return 50_000;
  if (['ho chi minh', 'hcm', 'sai gon'].includes(province)) {
    if (defaultOriginLiveDeliveryArea(address) === 'urban-hcm') return 20_000;
    return 30_000;
  }
  if (remoteProvinces.has(province)) return 50_000;
  if (northernProvinces.has(province)) return 40_000;
  if (centralAndSouthernProvinces.has(province)) return 30_000;
}
