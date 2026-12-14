const BANK_BIN_ALIASES: Array<[bin: string, aliases: string[]]> = [
  ['970436', ['vietcombank', 'vcb', 'ngoai thuong']],
  ['970422', ['mbbank', 'mb bank', 'mb', 'quan doi']],
  ['970407', ['techcombank', 'tcb', 'ky thuong']],
  ['970418', ['bidv', 'dau tu va phat trien']],
  ['970415', ['vietinbank', 'icb', 'ctg', 'cong thuong']],
  ['970416', ['acb', 'a chau']],
  ['970423', ['tpbank', 'tpb', 'tien phong']],
  ['970432', ['vpbank', 'vpb', 'viet nam thinh vuong']],
  ['970403', ['sacombank', 'stb', 'sai gon thuong tin']],
  ['970405', ['agribank', 'vba', 'nong nghiep']],
  ['970441', ['vib', 'quoc te']],
  ['970437', ['hdbank', 'hdb']],
  ['970448', ['ocb', 'phuong dong']],
  ['970443', ['shb', 'sai gon ha noi']],
  ['970426', ['msb', 'hang hai', 'maritime']],
  ['970440', ['seabank', 'seab', 'dong nam a']],
  ['970431', ['eximbank', 'eib', 'xuat nhap khau']],
  ['970449', ['lpbank', 'lpb', 'lienvietpostbank', 'loc phat']],
];

function normalizeText(value: string): string {
  return value
    .toLowerCase()
    .replace(/đ/g, 'd')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9\s]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

export function resolveVietQrBin(
  bankName?: string,
  explicitBin?: string,
): string | null {
  const cleanExplicit = explicitBin?.trim();
  if (cleanExplicit && /^\d{6}$/.test(cleanExplicit)) {
    return cleanExplicit;
  }
  if (!bankName) return null;
  const normalized = normalizeText(bankName);
  const compact = normalized.replace(/\s+/g, '');
  if (/^\d{6}$/.test(compact)) return compact;

  for (const [bin, aliases] of BANK_BIN_ALIASES) {
    for (const alias of aliases) {
      const compactAlias = alias.replace(/\s+/g, '');
      const wordMatch = new RegExp(`(?:^|\\s)${alias}(?:$|\\s)`).test(
        normalized,
      );
      if (normalized === alias || compact === compactAlias || wordMatch) {
        return bin;
      }
    }
  }
  return null;
}

function tlv(tag: string, value: string): string {
  const len = String(value.length).padStart(2, '0');
  return `${tag}${len}${value}`;
}

export function calculateVietQrCrc(payloadWithoutCrc: string): string {
  const data = `${payloadWithoutCrc}6304`;
  let crc = 0xffff;
  for (let i = 0; i < data.length; i += 1) {
    crc ^= data.charCodeAt(i) << 8;
    for (let j = 0; j < 8; j += 1) {
      crc = (crc & 0x8000) !== 0 ? ((crc << 1) ^ 0x1021) & 0xffff : (crc << 1) & 0xffff;
    }
  }
  return crc.toString(16).toUpperCase().padStart(4, '0');
}

export function buildVietQrPayload(params: {
  bin: string;
  accountNumber: string;
  amount?: number;
  description?: string;
}): string {
  const cleanAccount = params.accountNumber.replace(/\s+/g, '');
  const cleanBin = params.bin.trim();
  const amountValue =
    typeof params.amount === 'number' && Number.isFinite(params.amount) && params.amount > 0
      ? String(Math.round(params.amount))
      : '';
  const cleanDescription = (params.description || '')
    .replace(/đ/gi, 'd')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-zA-Z0-9\s-]/g, '')
    .trim()
    .slice(0, 50);

  const beneficiary = tlv('00', cleanBin) + tlv('01', cleanAccount);
  const merchantAccountInfo =
    tlv('00', 'A000000727') + tlv('01', beneficiary) + tlv('02', 'QRIBFTTA');

  const parts = [
    tlv('00', '01'),
    tlv('01', amountValue ? '12' : '11'),
    tlv('38', merchantAccountInfo),
    tlv('53', '704'),
    ...(amountValue ? [tlv('54', amountValue)] : []),
    tlv('58', 'VN'),
    ...(cleanDescription ? [tlv('62', tlv('08', cleanDescription))] : []),
  ];

  const payloadWithoutCrc = parts.join('');
  return `${payloadWithoutCrc}6304${calculateVietQrCrc(payloadWithoutCrc)}`;
}
