// src/main.ts
import dns from 'node:dns';
import { NestFactory } from '@nestjs/core';
import { ValidationPipe } from '@nestjs/common';
import cookieParser from 'cookie-parser';
import helmet from 'helmet';
import { AppModule } from './app.module';

// Ưu tiên IPv4 trước IPv6 để tránh lỗi timeout (ETIMEDOUT) khi gọi API Facebook / Meta ở Việt Nam
dns.setDefaultResultOrder('ipv4first');

async function bootstrap() {
  const app = await NestFactory.create(AppModule);
  app.use(
    helmet({
      crossOriginResourcePolicy: { policy: 'cross-origin' },
    }),
  );
  app.use(cookieParser());
  const configuredFrontends = (process.env.FRONTEND_URL ?? '')
    .split(',')
    .map((u) => u.trim().replace(/\/+$/, ''))
    .filter(Boolean);

  app.enableCors({
    origin: (origin, callback) => {
      // Cho phép request không có header origin (curl, mobile, server-side)
      if (!origin) return callback(null, true);

      const normalizedOrigin = origin.replace(/\/+$/, '');

      // Cho phép mọi port localhost, 127.0.0.1 và dải IP mạng LAN nội bộ (192.168.x.x, 10.x.x.x, 172.16-31.x.x)
      const isLocalhostOrLAN =
        /^https?:\/\/(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[0-1])\.\d+\.\d+)(:\d+)?$/.test(
          normalizedOrigin,
        );

      const isAllowedVercelPreview =
        /^https:\/\/(admin|frontend|shrimp-ai)(-[a-z0-9]+)*(-tnhd21804s-projects)?\.vercel\.app$/.test(
          normalizedOrigin,
        );

      if (
        isLocalhostOrLAN ||
        isAllowedVercelPreview ||
        configuredFrontends.includes(normalizedOrigin)
      ) {
        return callback(null, true);
      }
      return callback(new Error(`CORS blocked for origin: ${origin}`));
    },
    credentials: true,
    exposedHeaders: ['X-Session-Revoked'],
  });
  app.useGlobalPipes(
    new ValidationPipe({
      whitelist: true,
      transform: true,
      forbidNonWhitelisted: true,
    }),
  );
  await app.listen(Number(process.env.PORT ?? 4000), '0.0.0.0');
}
bootstrap();
