import * as bcrypt from 'bcrypt';
import * as nodemailer from 'nodemailer';
import { ServiceUnavailableException } from '@nestjs/common';
import type { ConfigService } from '@nestjs/config';
import type { JwtService } from '@nestjs/jwt';
import type { DeviceInfo } from '../shared/decorators/device.decorator';
import type { PrismaService } from '../shared/prisma/prisma.service';
import type { SessionService } from './session.service';
import type { TwoFactorService } from './two-factor.service';
import { MailService } from '../shared/mail/mail.service';
import { AuthService } from './auth.service';

jest.mock('@nestjs/config', () => ({ ConfigService: class {} }));
jest.mock('@nestjs/jwt', () => ({ JwtService: class {} }));
jest.mock('../shared/prisma/prisma.service', () => ({
  PrismaService: class {},
}));
jest.mock('./session.service', () => ({ SessionService: class {} }));
jest.mock('./two-factor.service', () => ({ TwoFactorService: class {} }));
jest.mock('nodemailer', () => ({
  createTransport: jest.fn(),
}));

const DEVICE: DeviceInfo = {
  id: 'device-1',
  name: 'Chrome',
  ip: '127.0.0.1',
  userAgent: 'jest',
};

describe('MailService', () => {
  afterEach(() => {
    jest.clearAllMocks();
  });

  it('returns false without throwing in production when SMTP send fails', async () => {
    const sendMail = jest.fn().mockRejectedValue(new Error('ETIMEDOUT'));
    (nodemailer.createTransport as jest.Mock).mockReturnValue({ sendMail });

    const config = {
      get: jest.fn((key: string) => {
        if (key === 'mail') {
          return {
            host: 'smtp.gmail.com',
            port: 587,
            user: 'u@gmail.com',
            pass: 'secret',
            from: 'u@gmail.com',
          };
        }
        if (key === 'mail.from') return 'u@gmail.com';
        if (key === 'env') return 'production';
        return undefined;
      }),
    } as unknown as ConfigService;

    const mail = new MailService(config);
    await expect(
      mail.sendOtp('test@gmail.com', '123456', 'REGISTER', 5),
    ).resolves.toBe(false);
    expect(sendMail).toHaveBeenCalledTimes(1);
  });

  it('returns false immediately when SMTP credentials are not configured', async () => {
    const config = {
      get: jest.fn((key: string) => (key === 'mail' ? {} : undefined)),
    } as unknown as ConfigService;

    const mail = new MailService(config);
    await expect(
      mail.sendOtp('test@gmail.com', '123456', 'REGISTER', 5),
    ).resolves.toBe(false);
    expect(nodemailer.createTransport).not.toHaveBeenCalled();
  });
});

describe('AuthService registration verification', () => {
  function makeAuth(sendOtpResult: boolean) {
    const baseUser = {
      id: 'user-1',
      email: 'dawndawn@gmail.com',
      name: 'Hai Dang',
      password: 'hashed-password',
      avatarUrl: null,
      role: 'USER',
      isActive: true,
      emailVerifiedAt: null as Date | null,
      twoFactorEnabled: false,
      twoFactorMethod: 'NONE',
    };

    const prisma = {
      user: {
        findUnique: jest.fn().mockResolvedValue(null),
        create: jest.fn().mockResolvedValue(baseUser),
        update: jest.fn().mockResolvedValue({
          ...baseUser,
          emailVerifiedAt: new Date('2026-12-16T00:00:00Z'),
        }),
      },
      otpToken: {
        updateMany: jest.fn().mockResolvedValue({ count: 0 }),
        create: jest.fn().mockResolvedValue({ id: 'otp-1' }),
        findFirst: jest.fn(),
        update: jest.fn(),
      },
    };

    const mail = {
      sendOtp: jest.fn().mockResolvedValue(sendOtpResult),
      sendNewDeviceAlert: jest.fn().mockResolvedValue(undefined),
    };

    const sessions = {
      createSessionForDevice: jest.fn().mockResolvedValue({
        accessToken: 'access-tok',
        refreshToken: 'refresh-tok',
        expiresIn: 900,
        session: { id: 'sess-1', deviceName: 'Chrome' },
        revokedOtherDevices: 0,
      }),
    };

    const config = {
      get: jest.fn((key: string) => {
        if (key === 'otp.ttlMinutes') return 5;
        if (key === 'otp.maxAttempts') return 5;
        return undefined;
      }),
    };

    const service = new AuthService(
      prisma as unknown as PrismaService,
      mail as unknown as MailService,
      {} as JwtService,
      config as unknown as ConfigService,
      sessions as unknown as SessionService,
      {} as TwoFactorService,
    );

    return { service, prisma, mail, sessions, baseUser };
  }

  it('keeps email unverified and expires the undelivered OTP when registration mail fails', async () => {
    const { service, prisma, sessions } = makeAuth(false);

    await expect(service.register({
      email: 'dawndawn@gmail.com',
      password: 'Password123',
      name: 'Hai Dang',
    })).rejects.toBeInstanceOf(ServiceUnavailableException);

    expect(prisma.user.update).not.toHaveBeenCalled();
    expect(prisma.otpToken.updateMany).toHaveBeenLastCalledWith({
      where: { id: 'otp-1', consumedAt: null },
      data: { consumedAt: expect.any(Date) },
    });
    expect(sessions.createSessionForDevice).not.toHaveBeenCalled();
  });

  it('returns OTP_SENT when SMTP email succeeds during register', async () => {
    const { service, prisma, sessions } = makeAuth(true);

    const res = await service.register({
      email: 'dawndawn@gmail.com',
      password: 'Password123',
      name: 'Hai Dang',
    });

    expect(res).toMatchObject({
      status: 'OTP_SENT',
      email: 'dawndawn@gmail.com',
    });
    expect(prisma.user.update).not.toHaveBeenCalled();
    expect(sessions.createSessionForDevice).not.toHaveBeenCalled();
  });

  it.each([
    { verifyOnly: true, status: 'EMAIL_VERIFIED', sessionsCreated: 0 },
    { verifyOnly: undefined, status: 'AUTHENTICATED', sessionsCreated: 1 },
  ])('returns $status after the user submits the registration OTP', async ({ verifyOnly, status, sessionsCreated }) => {
    const { service, prisma, mail, sessions, baseUser } = makeAuth(true);
    await service.register({ email: baseUser.email, password: 'Password123' });
    const code = mail.sendOtp.mock.calls[0][1];
    prisma.user.findUnique.mockResolvedValue(baseUser);
    prisma.otpToken.findFirst.mockResolvedValue({
      ...prisma.otpToken.create.mock.calls[0][0].data,
      id: 'otp-1',
      attempts: 0,
    });

    const result = await service.verifyRegistrationOtp({ email: baseUser.email, code, verifyOnly }, DEVICE);
    expect(result).toMatchObject({ status });
    if (verifyOnly) {
      expect(result).toEqual({ status: 'EMAIL_VERIFIED', email: baseUser.email });
    }
    expect(prisma.otpToken.update).toHaveBeenCalledWith({
      where: { id: 'otp-1' },
      data: { consumedAt: expect.any(Date) },
    });
    expect(prisma.user.update).toHaveBeenCalledWith({
      where: { id: baseUser.id },
      data: { emailVerifiedAt: expect.any(Date) },
    });
    expect(sessions.createSessionForDevice).toHaveBeenCalledTimes(sessionsCreated);
  });

  it('does not authenticate unverified users on login when SMTP fails', async () => {
    const { service, prisma, sessions, baseUser } = makeAuth(false);
    const passwordHash = await bcrypt.hash('Password123', 4);
    prisma.user.findUnique.mockResolvedValue({
      ...baseUser,
      password: passwordHash,
      emailVerifiedAt: null,
    });

    await expect(service.login(
      { email: 'dawndawn@gmail.com', password: 'Password123' },
      DEVICE,
    )).rejects.toBeInstanceOf(ServiceUnavailableException);

    expect(prisma.user.update).not.toHaveBeenCalled();
    expect(sessions.createSessionForDevice).not.toHaveBeenCalled();
  });

  it('reports failed registration OTP resends rather than a success message', async () => {
    const { service, prisma, baseUser } = makeAuth(false);
    prisma.user.findUnique.mockResolvedValue(baseUser);

    await expect(service.resendOtp(baseUser.email))
      .rejects.toBeInstanceOf(ServiceUnavailableException);
  });
});
