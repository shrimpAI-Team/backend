import { Module } from '@nestjs/common';
import { ChatController } from './chat.controller';
import { ChatService } from './chat.service';
import { ShrimpAnalysisModule } from '../shrimp-analysis/shrimp-analysis.module';

@Module({
  imports: [ShrimpAnalysisModule],
  controllers: [ChatController],
  providers: [ChatService],
  exports: [ChatService],
})
export class ChatModule {}
