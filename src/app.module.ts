// src/app.module.ts
import { MiddlewareConsumer, Module, NestModule } from '@nestjs/common';
import { ConfigModule } from '@nestjs/config';
import { APP_GUARD } from '@nestjs/core';
import { ThrottlerGuard, ThrottlerModule } from '@nestjs/throttler';
import configuration from './routes/shared/config/configuration';
import { PrismaModule } from './routes/shared/prisma/prisma.module';
import { MailModule } from './routes/shared/mail/mail.module';
import { AuthModule } from './routes/auth/auth.module';
import { UsersModule } from './routes/users/users.module';
import { ShrimpAnalysisModule } from './routes/shrimp-analysis/shrimp-analysis.module';
import { ChatModule } from './routes/chat/chat.module';
import { AdminModule } from './routes/admin/admin.module';
import { PondsModule } from './routes/ponds/ponds.module';
import { ShrimpShopModule } from './routes/shop/shop.module';
import { JwtAuthGuard } from './routes/shared/guards/jwt-auth.guard';
import { RolesGuard } from './routes/shared/guards/roles.guard';
import { DeviceMiddleware } from './routes/shared/middleware/device.middleware';

@Module({
  imports: [
    ConfigModule.forRoot({ isGlobal: true, load: [configuration] }),
    ThrottlerModule.forRoot([{ ttl: 60_000, limit: 120 }]),
    PrismaModule,
    MailModule,
    AuthModule,
    UsersModule,
    ShrimpAnalysisModule,
    ChatModule,
    AdminModule,
    PondsModule,
    ShrimpShopModule,
  ],
  providers: [
    { provide: APP_GUARD, useClass: ThrottlerGuard },
    { provide: APP_GUARD, useClass: JwtAuthGuard },
    { provide: APP_GUARD, useClass: RolesGuard },
  ],
})
export class AppModule implements NestModule {
  configure(consumer: MiddlewareConsumer) {
    consumer.apply(DeviceMiddleware).forRoutes('*');
  }
}
