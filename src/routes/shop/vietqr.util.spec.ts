import {
  buildVietQrPayload,
  calculateVietQrCrc,
  resolveVietQrBin,
} from './vietqr.util';

describe('vietqr.util', () => {
  it('resolves common Vietnamese bank names to 6-digit NAPAS BINs and honors explicit BIN override', () => {
    expect(resolveVietQrBin('MB Bank')).toBe('970422');
    expect(resolveVietQrBin('Ngân hàng TMCP Ngoại Thương Vietcombank')).toBe('970436');
    expect(resolveVietQrBin('TPBank')).toBe('970423');
    expect(resolveVietQrBin('VietinBank')).toBe('970415');
    expect(resolveVietQrBin('Techcombank')).toBe('970407');
    expect(resolveVietQrBin('Sacombank')).toBe('970403');
    expect(resolveVietQrBin('Eximbank')).toBe('970431');
    expect(resolveVietQrBin('Unknown Local Bank', '970454')).toBe('970454');
    expect(resolveVietQrBin('Unknown Local Bank')).toBeNull();
  });

  it('builds a valid EMVCo/NAPAS dynamic VietQR payload with CRC-16/CCITT-FALSE', () => {
    const payload = buildVietQrPayload({
      bin: '970423',
      accountNumber: '0123456789',
      amount: 150000,
      description: 'DH123456',
    });

    expect(payload).toContain('000201');
    expect(payload).toContain('010212');
    expect(payload).toContain('A000000727');
    expect(payload).toContain('0006970423011001234567890208QRIBFTTA');
    expect(payload).toContain('5303704');
    expect(payload).toContain('5406150000');
    expect(payload).toContain('5802VN');
    expect(payload).toContain('62120808DH123456');

    const bodyWithoutCrcValue = payload.slice(0, -4);
    const bodyWithoutCrcTag = bodyWithoutCrcValue.slice(0, -4);
    expect(bodyWithoutCrcValue.endsWith('6304')).toBe(true);
    expect(payload.slice(-4)).toBe(calculateVietQrCrc(bodyWithoutCrcTag));
  });

  it('builds a static QR (010211) when amount is omitted and strips diacritics from description', () => {
    const payload = buildVietQrPayload({
      bin: '970422',
      accountNumber: '0987 654 321',
      description: 'Thanh toán đơn TOM123',
    });

    expect(payload.startsWith('000201010211')).toBe(true);
    expect(payload).toContain('01100987654321');
    expect(payload).toContain('Thanh toan don TOM123');
    expect(payload).not.toContain('530370454');
  });
});
