import {
  Injectable,
  NotFoundException,
  ForbiddenException,
  Logger,
  BadRequestException,
} from '@nestjs/common';
import { open } from 'node:fs/promises';
import { basename, extname, join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { ConfigService } from '@nestjs/config';
import { PrismaService } from '../shared/prisma/prisma.service';
import { AquacultureExpert } from './aquaculture-expert';
import { ShrimpAnalysisService } from '../shrimp-analysis/shrimp-analysis.service';

type GeminiImage = { mimeType: string; data: string };
export const MAX_CHAT_IMAGE_BYTES = 10 * 1024 * 1024;
export const MAX_CHAT_IMAGES = 5;
const CHAT_IMAGE_TYPES = new Map([
  ['.jpg', 'image/jpeg'], ['.jpeg', 'image/jpeg'],
  ['.png', 'image/png'], ['.webp', 'image/webp'],
]);

@Injectable()
export class ChatService {
  private readonly logger = new Logger(ChatService.name);

  constructor(
    private readonly prisma: PrismaService,
    private readonly configService: ConfigService,
    private readonly shrimpAnalysis: ShrimpAnalysisService,
  ) {}

  /**
   * Lấy danh sách các cuộc trò chuyện của User
   */
  async getSessions(userId: string) {
    const sessions = await this.prisma.chatSession.findMany({
      where: { userId },
      orderBy: { updatedAt: 'desc' },
      include: {
        messages: {
          take: 1,
          orderBy: { createdAt: 'desc' },
          select: { content: true, createdAt: true, role: true },
        },
        _count: {
          select: { messages: true },
        },
      },
    });

    return sessions.map((s) => ({
      id: s.id,
      title: s.title,
      createdAt: s.createdAt,
      updatedAt: s.updatedAt,
      messageCount: s._count.messages,
      lastMessage: s.messages[0] || null,
    }));
  }

  /**
   * Tạo phiên trò chuyện mới
   */
  async createSession(userId: string, title?: string) {
    const session = await this.prisma.chatSession.create({
      data: {
        userId,
        title: title?.trim() || 'Cuộc trò chuyện mới',
      },
    });

    return {
      id: session.id,
      title: session.title,
      createdAt: session.createdAt,
      updatedAt: session.updatedAt,
      messageCount: 0,
      lastMessage: null,
    };
  }

  /**
   * Lấy chi tiết lịch sử tin nhắn của một phiên chat
   */
  async getSession(userId: string, sessionId: string) {
    const session = await this.prisma.chatSession.findUnique({
      where: { id: sessionId },
      include: {
        messages: {
          orderBy: { createdAt: 'asc' },
          include: { analysis: { select: { id: true, imageUrl: true } } },
        },
      },
    });

    if (!session) {
      throw new NotFoundException('Không tìm thấy cuộc trò chuyện này.');
    }

    if (session.userId !== userId) {
      throw new ForbiddenException('Bạn không có quyền truy cập cuộc trò chuyện này.');
    }

    return session;
  }

  /**
   * Xóa một phiên chat
   */
  async deleteSession(userId: string, sessionId: string) {
    const session = await this.prisma.chatSession.findUnique({
      where: { id: sessionId },
    });

    if (!session) {
      throw new NotFoundException('Không tìm thấy cuộc trò chuyện.');
    }

    if (session.userId !== userId) {
      throw new ForbiddenException('Bạn không có quyền xóa cuộc trò chuyện này.');
    }

    await this.prisma.chatSession.delete({
      where: { id: sessionId },
    });

    return { success: true, message: 'Đã xóa cuộc trò chuyện thành công.' };
  }

  /**
   * Gửi tin nhắn và nhận phản hồi từ AI
   */
  async sendMessage(userId: string, sessionId: string, userContent: string, analysisId?: string, uploadedImages: Buffer[] = []) {
    const session = await this.prisma.chatSession.findUnique({
      where: { id: sessionId },
      include: {
        messages: {
          orderBy: [{ createdAt: 'desc' }, { id: 'desc' }],
          take: 12, // Lấy 12 tin nhắn gần nhất để giữ mạch ngữ cảnh
        },
      },
    });

    if (!session) {
      throw new NotFoundException('Không tìm thấy cuộc trò chuyện này.');
    }

    if (session.userId !== userId) {
      throw new ForbiddenException('Bạn không có quyền truy cập cuộc trò chuyện này.');
    }

    const history = session.messages.reverse();
    if (uploadedImages.length + Number(Boolean(analysisId)) > MAX_CHAT_IMAGES) {
      throw new BadRequestException('Mỗi tin nhắn gửi tối đa 5 ảnh.');
    }
    const analysis = analysisId ? await this.getAnalysisAttachment(userId, analysisId) : undefined;
    const totalBytes = uploadedImages.reduce((sum, bytes) => sum + bytes.length, analysis?.size ?? 0);
    if (totalBytes > MAX_CHAT_IMAGE_BYTES) {
      throw new BadRequestException('Tổng dung lượng ảnh tối đa 10 MB.');
    }
    const images = uploadedImages.map((bytes) => this.getUploadedImage(bytes));
    if (analysis) images.unshift(analysis.image);
    const attachment = images.length ? {
      images,
      context: analysis
        ? `Ảnh đầu tiên là ảnh đã phân tích. ${analysis.context} Các ảnh tiếp theo, nếu có, được tải trực tiếp và chưa qua phân loại shrimpAI.`
        : 'Các ảnh được tải trực tiếp và chưa qua phân loại shrimpAI. Hãy trả lời theo câu hỏi và đặc điểm thực sự thấy được.',
    } : undefined;

    // 1. Lưu tin nhắn của người dùng vào Database
    await this.prisma.chatMessage.create({
      data: {
        chatSessionId: sessionId,
        role: 'user',
        content: userContent,
        analysisId: analysis?.id,
      },
    });

    // 2. Cập nhật tiêu đề phiên chat nếu đây là câu hỏi đầu tiên
    if (session.title === 'Cuộc trò chuyện mới' || session.title === 'Đoạn chat mới') {
      const newTitle = userContent.length > 35 ? `${userContent.substring(0, 35)}...` : userContent;
      await this.prisma.chatSession.update({
        where: { id: sessionId },
        data: { title: newTitle },
      });
    }

    // 3. Xử lý gọi AI qua Google Gemini API
    let aiResponseText = '';
    let imageReplyFailure = 'Gemini chưa được cấu hình trên máy chủ.';
    const geminiApiKey = this.configService.get<string>('gemini.apiKey');
    const geminiModel = this.configService.get<string>('gemini.model') || 'gemini-2.5-flash-lite';

    if (geminiApiKey && geminiApiKey.trim().length > 10) {
      try {
        this.logger.log(`Đang gọi Google Gemini (${geminiModel})...`);
        aiResponseText = await this.callGeminiApi(
          geminiApiKey,
          geminiModel,
          history,
          userContent,
          attachment,
        );
      } catch (geminiErr: any) {
        this.logger.warn(`Lỗi Gemini API: ${geminiErr.message}`);
        imageReplyFailure = geminiErr instanceof GeminiRequestError
          ? geminiErr.userMessage
          : 'Kết nối đến Gemini bị gián đoạn. Vui lòng thử gửi lại ảnh sau.';
      }
    }

    // Dự phòng tri thức chuyên gia Thủy sản shrimpAI nếu chưa cấu hình key hoặc có lỗi
    if (!aiResponseText) {
      aiResponseText = attachment
        ? `Trợ lý chưa xem được ảnh. ${imageReplyFailure}`
        : AquacultureExpert.generateResponse(userContent, history);
    }

    // 4. Lưu phản hồi của AI vào Database
    const assistantMsg = await this.prisma.chatMessage.create({
      data: {
        chatSessionId: sessionId,
        role: 'assistant',
        content: aiResponseText,
      },
    });

    // 5. Cập nhật thời gian updatedAt của session
    await this.prisma.chatSession.update({
      where: { id: sessionId },
      data: { updatedAt: new Date() },
    });

    return assistantMsg;
  }

  private getUploadedImage(bytes: Buffer): GeminiImage {
    const signature = bytes.subarray(0, 12).toString('hex');
    const mimeType = signature.startsWith('ffd8ff') ? 'image/jpeg'
      : signature.startsWith('89504e470d0a1a0a') ? 'image/png'
      : signature.startsWith('52494646') && signature.endsWith('57454250') ? 'image/webp'
      : undefined;
    if (!mimeType) throw new BadRequestException('Chỉ hỗ trợ ảnh JPG, PNG hoặc WEBP.');
    return { mimeType, data: bytes.toString('base64') };
  }

  private async getAnalysisAttachment(userId: string, analysisId: string) {
    const analysis = await this.prisma.shrimpAnalysis.findFirst({
      where: { id: analysisId, userId },
      select: { id: true, imageUrl: true, species: true, scientificName: true, confidence: true },
    });
    if (!analysis) throw new NotFoundException('Không tìm thấy ảnh đã phân tích.');

    const filename = basename(analysis.imageUrl);
    const mimeType = CHAT_IMAGE_TYPES.get(extname(filename).toLowerCase());
    if (analysis.imageUrl !== `/shrimp-analysis/image/${filename}` || !mimeType) {
      throw new BadRequestException('Định dạng ảnh đính kèm không được hỗ trợ.');
    }

    let data: string;
    let size: number;
    try {
      const file = await open(join(this.shrimpAnalysis.getUploadsDir(), filename), 'r');
      try {
        ({ size } = await file.stat());
        if (size === 0 || size > MAX_CHAT_IMAGE_BYTES) {
          throw new BadRequestException('Ảnh đính kèm phải có dung lượng lớn hơn 0 và tối đa 10 MB.');
        }
        const bytes = await file.readFile();
        data = bytes.toString('base64');
      } finally {
        await file.close();
      }
    } catch (error) {
      if (error instanceof BadRequestException) throw error;
      throw new NotFoundException('Không tìm thấy tệp ảnh của kết quả phân tích.');
    }
    const identified = analysis.species !== 'Chưa xác định' && analysis.species !== 'Không phát hiện tôm';
    return {
      id: analysis.id,
      size,
      image: { mimeType, data },
      context: identified
        ? `Bộ phân loại shrimpAI gợi ý ${analysis.species} (${analysis.scientificName}), điểm ${analysis.confidence}%.`
        : 'Bộ phân loại shrimpAI chưa xác định được loài trong ảnh.',
    };
  }

  /**
   * Gọi Google Gemini REST API trực tiếp
   */
  private async callGeminiApi(
    apiKey: string,
    modelName: string,
    historyMessages: Array<{ role: string; content: string }>,
    newPrompt: string,
    attachment?: { images: GeminiImage[]; context: string },
  ): Promise<string> {
    const systemInstruction = `Bạn là Trợ lý AI Chuyên gia Thủy sản & Bệnh học Tôm của hệ thống shrimpAI (Việt Nam).
Nhiệm vụ của bạn là tư vấn chuyên sâu, chính xác, thực tiễn và khoa học cho người nuôi tôm và kỹ sư thủy sản.
Các lĩnh vực chuyên môn:
1. Giống tôm & Giải phẫu: Tôm thẻ chân trắng (Litopenaeus vannamei), Tôm sú (Penaeus monodon), Tôm càng xanh (Macrobrachium rosenbergii).
2. Dịch bệnh thủy sản: Đốm trắng (WSSV), Hoại tử gan tụy cấp (AHPND/EMS), Vi bào tử trùng (EHP), Phân trắng (WFD), Đầu vàng (YHV), Đục cơ cong thân (IMNV).
3. Quản lý chất lượng nước: pH (7.5-8.5), Độ kiềm (120-160 mg/L), Oxy hòa tan DO (> 4.5 mg/L), Xử lý khí độc NH3, NO2-, H2S bằng Yucca, vôi, vi sinh, muối hột.
4. Kỹ thuật cho ăn, quản lý FCR, bố trí quạt nước, công nghệ vi sinh Biofloc, ủ EM tỏi / EM chuối.
Quy chuẩn trả lời:
- Luôn trả lời bằng tiếng Việt chuẩn mực, mạch lạc, tích cực và thân thiện.
- Khi có ảnh tôm, mô tả các đặc điểm thấy được và đối chiếu với kết quả phân loại được cung cấp. Tư vấn đúng loài được hỏi, tránh tự chuyển sang tôm thẻ chân trắng. Nếu chưa đủ căn cứ xác định loài, nêu rõ điểm còn thiếu và hỏi thêm góc chụp.
- Trình bày định dạng Markdown rõ ràng, sử dụng tiêu đề H3 (###), bảng biểu Markdown so sánh khi cần, gạch đầu dòng và trích dẫn ghi chú (> 💡).`;

    const contents: any[] = [];

    // Chuyển đổi lịch sử chat sang định dạng Gemini
    for (const msg of historyMessages) {
      contents.push({
        role: msg.role === 'assistant' ? 'model' : 'user',
        parts: [{ text: msg.content }],
      });
    }

    // Thêm câu hỏi mới của người dùng
    contents.push({
      role: 'user',
      parts: attachment
        ? [{ text: `${attachment.context}\n\nCâu hỏi của người dùng:\n${newPrompt}` },
          ...attachment.images.map((image) => ({ inlineData: image }))]
        : [{ text: newPrompt }],
    });

    // Hỗ trợ thử các model mới nhất của Google Gemini (ưu tiên model ổn định và nhanh nhất)
    const legacyBrokenModels = new Set(['gemini-3.8-flash', 'gemini-2.5-flash', 'gemini-1.5-flash']);
    const modelsToTry = [
      ...(modelName && !legacyBrokenModels.has(modelName) ? [modelName] : []),
      'gemini-2.5-flash-lite',
      'gemini-3.5-flash-lite',
      'gemini-flash-lite-latest',
      'gemini-3.1-flash-lite',
      'gemini-flash-latest',
    ];
    const uniqueModels = [...new Set(modelsToTry)];

    let lastError: unknown;
    let retried = false;
    const deadline = Date.now() + 38_000;

    for (const model of uniqueModels) {
      try {
        const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`;

        const payload = {
          contents,
          systemInstruction: {
            parts: [{ text: systemInstruction }],
          },
          generationConfig: {
            temperature: 0.6,
            maxOutputTokens: 2500,
          },
        };

        const body = JSON.stringify(payload);
        const request = () => {
          const remaining = deadline - Date.now();
          if (remaining <= 0) throw new GeminiRequestError('Gemini request deadline exceeded', 'Gemini phản hồi quá chậm. Vui lòng thử lại sau.');
          return fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'x-goog-api-key': apiKey },
          body,
          signal: AbortSignal.timeout(Math.min(18_000, remaining)),
          });
        };
        let res = await request();
        const retryAfter = res.headers.get('retry-after');
        const waitMs = retryAfter === null ? 1200
          : /^\d+$/.test(retryAfter) ? Number(retryAfter) * 1000
          : Date.parse(retryAfter) - Date.now();
        if ([502, 503, 504, 429].includes(res.status) && !retried
          && Number.isFinite(waitMs) && waitMs <= 2500 && Date.now() + Math.max(waitMs, 500) + 4000 < deadline
          && (res.status !== 429 || retryAfter !== null)) {
          retried = true;
          await res.body?.cancel();
          await delay(Math.max(waitMs, 500));
          res = await request();
        }

        if (!res.ok) {
          const status = res.status;
          await res.body?.cancel();
          const userMessage = status === 429 ? 'Gemini đang giới hạn lượt gọi. Vui lòng thử lại sau ít phút.'
            : status === 401 || status === 403 ? 'Máy chủ chưa có quyền gọi Gemini. Hãy báo quản trị viên kiểm tra cấu hình.'
            : status >= 500 ? 'Gemini đang tạm thời không khả dụng. Vui lòng thử lại sau ít phút.'
            : 'Gemini không xử lý được yêu cầu này. Vui lòng thử lại với ảnh khác hoặc gửi câu hỏi bằng văn bản.';
          throw new GeminiRequestError(`Google API status ${status} (${model})`, userMessage, status);
        }

        const data = (await res.json()) as any;
        const text = data?.candidates?.[0]?.content?.parts
          ?.filter((part: { text?: string; thought?: boolean }) => !part.thought && typeof part.text === 'string')
          .map((part: { text: string }) => part.text)
          .join('\n');

        if (text && text.trim().length > 0) {
          return text;
        }
        throw new GeminiRequestError('Gemini returned no visible reply', 'Gemini chưa trả về câu trả lời. Vui lòng thử lại.');
      } catch (error) {
        const err = error instanceof Error && error.name === 'TimeoutError'
          ? new GeminiRequestError('Gemini request timed out', 'Gemini phản hồi quá chậm. Vui lòng thử lại sau.')
          : error;
        if (err instanceof GeminiRequestError && [400, 401, 403, 429].includes(err.status ?? 0)) throw err;
        if (lastError === undefined || !(err instanceof GeminiRequestError && err.status === 404)) lastError = err;
        this.logger.debug(`Thử model ${model} thất bại: ${err instanceof Error ? err.message : 'Lỗi không xác định'}`);
        if (Date.now() >= deadline) break;
      }
    }

    throw lastError || new Error('Không nhận được nội dung phản hồi từ Gemini API.');
  }
}

class GeminiRequestError extends Error {
  constructor(message: string, readonly userMessage: string, readonly status?: number) {
    super(message);
  }
}


