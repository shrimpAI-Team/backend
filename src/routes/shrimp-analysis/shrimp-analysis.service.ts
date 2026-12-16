import { Injectable, Logger, NotFoundException, ServiceUnavailableException } from '@nestjs/common';
import * as fs from 'fs';
import * as path from 'path';
import * as os from 'os';
import { spawn } from 'child_process';
import { randomUUID } from 'crypto';
import { PrismaService } from '../shared/prisma/prisma.service';
import {
  ShrimpResultDto,
  ShrimpDetectionDto,
  ShrimpAutoResultDto,
  ShrimpGroupResultDto,
  ShrimpHistoryFilterDto,
  ShrimpHistoryResponseDto,
} from './dto/shrimp-result.dto';

const GROUP_SCAN_TIMEOUT_MS = 120_000;
const GROUP_HISTORY_LABEL = 'Ảnh nhóm';

const GROUP_SPECIES_LABELS = new Map<string, string>([
  ['the_chan_trang', 'Tôm thẻ chân trắng'],
  ['tom_su', 'Tôm sú'],
  ['tom_cang_xanh', 'Tôm càng xanh'],
  ['tom_dat', 'Tôm đất'],
  ['tom_hum', 'Tôm hùm'],
  ['tom_hum_dat', 'Tôm hùm đất (Crawfish)'],
  ['tom_tit', 'Tôm tít (Bề bề)'],
  ['tep_kieng', 'Tép cảnh (Cherry Shrimp)'],
]);

export interface UploadedFileParam {
  buffer: Buffer;
  originalname: string;
  mimetype: string;
  size: number;
}

@Injectable()
export class ShrimpAnalysisService {
  private readonly logger = new Logger(ShrimpAnalysisService.name);
  readonly pythonApiUrl = (
    process.env.SHRIMP_AI_ENGINE_URL?.trim() || 'http://127.0.0.1:8000'
  ).replace(/\/+$/, '');
  private readonly uploadsDir = path.join(process.cwd(), 'uploads', 'analyses');

  constructor(private readonly prisma: PrismaService) {
    this.ensureUploadsDir();
  }

  public getUploadsDir(): string {
    this.ensureUploadsDir();
    return this.uploadsDir;
  }

  private ensureUploadsDir(): void {
    if (!fs.existsSync(this.uploadsDir)) {
      try {
        fs.mkdirSync(this.uploadsDir, { recursive: true });
      } catch (err: any) {
        this.logger.error(`Không thể tạo thư mục uploads: ${err.message}`);
      }
    }
  }

  /**
   * Lưu ảnh đã train/giám định vào ổ đĩa và trả về đường dẫn tương đối
   */
  private saveImageFile(file: UploadedFileParam): { relativeUrl: string; savedFilename: string } {
    this.ensureUploadsDir();
    const originalExt = path.extname(file.originalname || '').toLowerCase() || '.jpg';
    const rawBaseName = path.basename(file.originalname || 'shrimp', originalExt);
    const safeBase = rawBaseName.replace(/[^a-zA-Z0-9_-]/g, '_').substring(0, 40);
    const uniqueSuffix = `${Date.now()}_${Math.random().toString(36).substring(2, 8)}`;
    const savedFilename = `${safeBase}_${uniqueSuffix}${originalExt}`;
    const targetPath = path.join(this.uploadsDir, savedFilename);

    fs.writeFileSync(targetPath, file.buffer);
    return {
      savedFilename,
      relativeUrl: `/shrimp-analysis/image/${savedFilename}`,
    };
  }

  /**
   * Phân tích hình ảnh tôm theo đa tiêu chí:
   * 1. Giống loài (YOLOv8 AI Classification)
   * 2. Sắc tố & Màu sắc vỏ (Color Profile)
   * 3. Dấu hiệu bất thường & Bệnh lý (WSSV, đen mang, đục cơ)
   */
  async analyze(file: UploadedFileParam, userId?: string): Promise<ShrimpResultDto> {
    // Lưu ảnh người dùng đã gửi vào hệ thống lưu trữ
    const { relativeUrl, savedFilename } = this.saveImageFile(file);

    let rawResult: ShrimpResultDto | null = null;

    // 1. Thử gọi FastAPI microservice (port 8000)
    try {
      const response = await this.requestPython(file, 'predict', 15000);

      if (response.ok) {
        const data = (await response.json()) as any;
        if (data && data.success && data.analysis_contract_version >= 6 && ['shrimp', 'no_shrimp', 'uncertain'].includes(data.image_content_status)) {
          rawResult = this.mapToResultDto(data, 'FASTAPI_ONLINE');
        } else if (data?.success) {
          this.logger.warn('Python AI server đang chạy phiên bản cũ. Chuyển sang script phân tích hiện tại.');
        }
      } else {
        this.logger?.warn(`Shrimp AI engine /predict returned HTTP ${response.status}`);
      }
    } catch (error: unknown) {
      const reason = error instanceof Error ? error.name : 'unknown error';
      this.logger?.warn(`Shrimp AI engine request failed (${reason}). Trying local inference.`);
    }

    // 2. Thử gọi qua Python script (predict.py) bằng venv python
    if (!rawResult) {
      const scriptPath = this.getScriptPath();
      const pythonBin = this.getPythonPath();

      if (scriptPath && fs.existsSync(scriptPath)) {
        const safeFilenameTemp = (file.originalname || 'shrimp.jpg').replace(/[^a-zA-Z0-9._-]/g, '_');
        const tempPath = path.join(os.tmpdir(), `shrimp_${Date.now()}_${safeFilenameTemp}`);

        try {
          fs.writeFileSync(tempPath, file.buffer);
          const resultJson = await this.runPythonScript(pythonBin, scriptPath, tempPath);

          if (fs.existsSync(tempPath)) {
            fs.unlinkSync(tempPath);
          }

          if (resultJson && resultJson.success && ['shrimp', 'no_shrimp', 'uncertain'].includes(resultJson.image_content_status)) {
            rawResult = this.mapToResultDto(resultJson, 'VISION_AI_ACTIVE');
          }
        } catch (scriptError: any) {
          this.logger.warn(`Lỗi khi thực thi Python script: ${scriptError.message}`);
          if (fs.existsSync(tempPath)) {
            try { fs.unlinkSync(tempPath); } catch {}
          }
        }
      }
    }

    // 3. Gemini Vision is available only when explicitly enabled for image analysis.
    if (!rawResult) {
      rawResult = await this.analyzeWithGeminiVision(file);
    }

    if (!rawResult) {
      // Failed inference must not produce or persist a fabricated analysis.
      try { fs.unlinkSync(path.join(this.uploadsDir, savedFilename)); } catch {}
      throw new ServiceUnavailableException('Không thể phân tích ảnh. Vui lòng kiểm tra dịch vụ nhận diện tôm và thử lại.');
    }

    // Rejected/unverified inputs are not shrimp analysis history.
    if (rawResult.imageContentStatus !== 'shrimp') {
      try { fs.unlinkSync(path.join(this.uploadsDir, savedFilename)); } catch {}
      return rawResult;
    }

    rawResult.imageUrl = relativeUrl;

    // 4. Lưu lịch sử phân tích/huấn luyện vào Database theo User
    if (userId) {
      try {
        const saved = await this.prisma.shrimpAnalysis.create({
          data: {
            userId,
            imageUrl: relativeUrl,
            originalName: file.originalname || savedFilename,
            species: rawResult.species,
            scientificName: rawResult.scientificName,
            confidence: rawResult.confidence,
            healthStatus:
              rawResult.healthStatus ||
              rawResult.abnormalities?.healthSummary ||
              'Chưa đánh giá',
            commercialGrade: rawResult.commercialGrade,
            description: rawResult.description,
            abnormalDetected: rawResult.abnormalDetected,
            alerts: rawResult.alerts || [],
            modelStatus: rawResult.modelStatus,
            processingTime: rawResult.processingTime,
            imageDimensions: rawResult.imageDimensions,
            colorAnalysis: (rawResult.colorAnalysis as any) ?? undefined,
            abnormalities: (rawResult.abnormalities as any) ?? undefined,
          },
        });

        rawResult.id = saved.id;
        this.logger.log(`Đã lưu lịch sử giám định/train của user ${userId} thành công (ID: ${saved.id})`);
      } catch (dbErr: any) {
        this.logger.error(`Lỗi khi lưu lịch sử phân tích vào database: ${dbErr.message}`);
      }
    }

    return rawResult;
  }

  private requestPython(file: UploadedFileParam, endpoint: string, timeout: number) {
    const blob = new Blob([new Uint8Array(file.buffer)], { type: file.mimetype || 'image/jpeg' });
    const body = new FormData();
    body.append('file', blob, file.originalname || 'shrimp.jpg');
    return fetch(`${this.pythonApiUrl}/${endpoint}`, {
      method: 'POST', body, signal: AbortSignal.timeout(timeout),
    });
  }

  async analyzeAuto(file: UploadedFileParam, userId?: string): Promise<ShrimpAutoResultDto> {
    let group: ShrimpGroupResultDto | null = null;
    try {
      group = await this.analyzeGroup(file);
    } catch (error) {
      if (!(error instanceof ServiceUnavailableException)) throw error;
      this.logger?.warn?.(
        `Nhận diện nhiều giống tôm tạm không khả dụng (${error.message}); chuyển sang phân tích đơn.`,
      );
    }

    if (group && group.detections.length + group.unidentifiedCount > 1) {
      return { mode: 'group', result: userId ? await this.saveGroupAnalysis(file, group, userId) : group };
    }

    return { mode: 'single', result: await this.analyze(file, userId) };
  }

  async analyzeGroupAndSave(file: UploadedFileParam, userId?: string) {
    const group = await this.analyzeGroup(file);
    return userId && group.detections.length + group.unidentifiedCount > 0
      ? this.saveGroupAnalysis(file, group, userId)
      : group;
  }

  private async saveGroupAnalysis(file: UploadedFileParam, group: ShrimpGroupResultDto, userId: string) {
    const id = randomUUID();
    const mimeType = this.detectImageMime(file);
    const extension = mimeType === 'image/jpeg' ? 'jpg' : mimeType.split('/')[1];
    const species = [...new Set(group.detections.map((entry) => entry.species))];
    if (group.unidentifiedCount > 0) species.push('Chưa xác định');
    try {
      await this.prisma.shrimpAnalysis.create({
        data: {
          id,
          userId,
          imageUrl: `/shrimp-analysis/group-image/${id}.${extension}`,
          originalName: file.originalname,
          species: GROUP_HISTORY_LABEL,
          scientificName: '',
          confidence: 0,
          healthStatus: 'Chưa đánh giá',
          alerts: [],
          description: species.join(', '),
          groupResult: {
            detections: group.detections.map(({ speciesId, species, box }) => ({ speciesId, species, box })),
            unidentifiedCount: group.unidentifiedCount,
            ...(group.unidentifiedBoxes && { unidentifiedBoxes: group.unidentifiedBoxes }),
          },
          groupImage: { create: { mimeType, data: new Uint8Array(file.buffer) } },
        },
      });
      return { ...group, id };
    } catch (error) {
      this.logger.error('Không thể lưu kết quả phân tích nhóm vào lịch sử.', error);
      return group;
    }
  }

  getGroupImage(analysisId: string) {
    return this.prisma.shrimpGroupImage.findUnique({
      where: { analysisId },
      select: { mimeType: true, data: true },
    });
  }

  async analyzeGroup(file: UploadedFileParam): Promise<ShrimpGroupResultDto> {
    try {
      const response = await this.requestPython(file, 'predict-group', GROUP_SCAN_TIMEOUT_MS);
      if (response.ok) return this.mapGroupResult(await response.json());
      this.logger?.warn(`Shrimp AI engine /predict-group returned HTTP ${response.status}.`);
    } catch (error: unknown) {
      const reason = error instanceof Error ? error.name : 'unknown error';
      this.logger?.warn(`Shrimp AI engine /predict-group failed (${reason}). Trying local inference.`);
    }

    const scriptPath = this.getScriptPath?.();
    if (scriptPath) {
      const imagePath = path.join(os.tmpdir(), `shrimp_group_${randomUUID()}`);
      try {
        fs.writeFileSync(imagePath, file.buffer);
        const data = await this.runPythonScript(
          this.getPythonPath(), scriptPath, imagePath, ['--group'], GROUP_SCAN_TIMEOUT_MS,
        );
        return this.mapGroupResult(data);
      } catch (error) {
        this.logger?.warn?.(`Nhận diện nhiều giống tôm thất bại: ${error instanceof Error ? error.message : String(error)}`);
      } finally {
        try {
          fs.rmSync(imagePath, { force: true });
        } catch (error) {
          this.logger?.warn?.(`Không thể dọn ảnh tạm: ${String(error)}`);
        }
      }
    }

    const geminiGroup = await this.analyzeGroupWithGeminiVision?.(file);
    if (geminiGroup) {
      return geminiGroup;
    }

    throw new ServiceUnavailableException('Chưa thể nhận diện nhiều giống tôm. Vui lòng thử lại sau.');
  }

  private mapGroupResult(data: any): ShrimpGroupResultDto {
    if (data?.success !== true || !Array.isArray(data.detections) ||
        !Number.isSafeInteger(data.unidentified_count) || data.unidentified_count < 0) {
      throw new Error('Kết quả nhận diện nhiều giống tôm không hợp lệ.');
    }

    const detections = data.detections.map((detection: any): ShrimpDetectionDto => {
      const { species_id: speciesId, species, box } = detection ?? {};
      if (typeof speciesId !== 'string' || !speciesId.trim() || typeof species !== 'string' || !species.trim() ||
          !this.isGroupBox(box)) {
        throw new Error('Vị trí hoặc giống tôm trả về không hợp lệ.');
      }
      return { speciesId, species, box };
    });
    const result: ShrimpGroupResultDto = { detections, unidentifiedCount: data.unidentified_count };
    if (data.unidentified_boxes !== undefined) {
      if (!Array.isArray(data.unidentified_boxes) || data.unidentified_boxes.length > result.unidentifiedCount ||
          !data.unidentified_boxes.every((box: unknown) => this.isGroupBox(box))) {
        throw new Error('Vị trí tôm chưa xác định giống không hợp lệ.');
      }
      result.unidentifiedBoxes = data.unidentified_boxes;
    }
    return result;
  }

  private isGroupBox(box: unknown): box is ShrimpDetectionDto['box'] {
    return Array.isArray(box) && box.length === 4 &&
      box.every((value) => Number.isFinite(value) && value >= 0 && value <= 1) &&
      box[0] < box[2] && box[1] < box[3];
  }

  /**
   * Lấy danh sách lịch sử của người dùng hiện tại
   */
  async getHistory(userId: string, filter: ShrimpHistoryFilterDto = {}): Promise<ShrimpHistoryResponseDto> {
    const page = Math.max(1, Number(filter.page) || 1);
    const limit = Math.max(1, Math.min(100, Number(filter.limit) || 12));
    const skip = (page - 1) * limit;

    const where: any = { userId };

    if (filter.species && filter.species !== 'all') {
      where.AND = [{ OR: [
        { species: { contains: filter.species, mode: 'insensitive' } },
        { species: GROUP_HISTORY_LABEL, description: { contains: filter.species, mode: 'insensitive' } },
      ] }];
    }

    if (filter.status === 'healthy') {
      where.abnormalDetected = false;
      where.healthStatus = { not: 'Chưa đánh giá' };
    } else if (filter.status === 'warning') {
      where.abnormalDetected = true;
    }

    if (filter.search && filter.search.trim()) {
      const q = filter.search.trim();
      where.OR = [
        { species: { contains: q, mode: 'insensitive' } },
        { scientificName: { contains: q, mode: 'insensitive' } },
        { originalName: { contains: q, mode: 'insensitive' } },
        { healthStatus: { contains: q, mode: 'insensitive' } },
        { description: { contains: q, mode: 'insensitive' } },
      ];
    }

    const [items, total, allUserItems] = await Promise.all([
      this.prisma.shrimpAnalysis.findMany({
        where,
        orderBy: { createdAt: 'desc' },
        skip,
        take: limit,
      }),
      this.prisma.shrimpAnalysis.count({ where }),
      this.prisma.shrimpAnalysis.findMany({
        where: { userId },
        select: { species: true, abnormalDetected: true, confidence: true, healthStatus: true },
      }),
    ]);

    // Tính toán số liệu thống kê tổng quát của user
    const totalCount = allUserItems.length;
    const healthyCount = allUserItems.filter((i) => !i.abnormalDetected && !!i.healthStatus && i.healthStatus !== 'Chưa đánh giá').length;
    const warningCount = allUserItems.filter((i) => i.abnormalDetected).length;
    const scoredItems = allUserItems.filter((item) => item.species !== GROUP_HISTORY_LABEL);
    const avgConfidence = scoredItems.length > 0
      ? Number((scoredItems.reduce((acc, curr) => acc + curr.confidence, 0) / scoredItems.length).toFixed(1))
      : 0;

    const speciesBreakdown: Record<string, number> = {};
    for (const item of allUserItems) {
      speciesBreakdown[item.species] = (speciesBreakdown[item.species] || 0) + 1;
    }

    return {
      items,
      total,
      page,
      limit,
      totalPages: Math.ceil(total / limit) || 1,
      stats: {
        totalCount,
        healthyCount,
        warningCount,
        avgConfidence,
        speciesBreakdown,
      },
    };
  }

  /**
   * Lấy chi tiết 1 mẫu giám định
   */
  async getHistoryById(id: string, userId: string) {
    const item = await this.prisma.shrimpAnalysis.findFirst({
      where: { id, userId },
    });
    if (!item) {
      throw new NotFoundException('Không tìm thấy bản ghi giám định này.');
    }
    return item;
  }

  /**
   * Xóa 1 mẫu khỏi lịch sử
   */
  async deleteHistory(id: string, userId: string) {
    const item = await this.prisma.shrimpAnalysis.findFirst({
      where: { id, userId },
    });
    if (!item) {
      throw new NotFoundException('Không tìm thấy bản ghi giám định để xóa.');
    }

    // Xóa file ảnh trên ổ đĩa nếu tồn tại
    if (item.imageUrl && item.imageUrl.includes('/shrimp-analysis/image/')) {
      const filename = path.basename(item.imageUrl);
      const filePath = path.join(this.uploadsDir, filename);
      if (fs.existsSync(filePath)) {
        try { fs.unlinkSync(filePath); } catch {}
      }
    }

    await this.prisma.shrimpAnalysis.delete({
      where: { id },
    });

    return { success: true, message: 'Đã xóa bản ghi lịch sử thành công.' };
  }

  /**
   * Xóa toàn bộ lịch sử của người dùng
   */
  async clearAllHistory(userId: string) {
    const items = await this.prisma.shrimpAnalysis.findMany({
      where: { userId },
      select: { imageUrl: true },
    });

    for (const item of items) {
      if (item.imageUrl && item.imageUrl.includes('/shrimp-analysis/image/')) {
        const filename = path.basename(item.imageUrl);
        const filePath = path.join(this.uploadsDir, filename);
        if (fs.existsSync(filePath)) {
          try { fs.unlinkSync(filePath); } catch {}
        }
      }
    }

    const res = await this.prisma.shrimpAnalysis.deleteMany({
      where: { userId },
    });

    return { success: true, count: res.count, message: 'Đã xóa toàn bộ lịch sử thành công.' };
  }

  private mapToResultDto(data: any, defaultStatus: string): ShrimpResultDto {
    const confidence = Number(data.confidence);
    if (!Number.isFinite(confidence) || confidence < 0 || confidence > 100 ||
        typeof data.species !== 'string' || !data.species.trim()) {
      throw new Error('Kết quả phân loại AI không hợp lệ');
    }
    const configuredThreshold = Number(data.classification_threshold ?? 80);
    const threshold = Number.isFinite(configuredThreshold) && configuredThreshold >= 1 && configuredThreshold <= 100
      ? configuredThreshold : 80;
    const imageContentStatus = ['shrimp', 'no_shrimp', 'uncertain'].includes(data.image_content_status)
      ? data.image_content_status : 'unverified';
    const rejected = imageContentStatus === 'no_shrimp';
    const uncertain = imageContentStatus !== 'shrimp' || data.identification_status === 'uncertain' || data.species === 'Chưa xác định' || confidence < threshold;
    const candidateSpecies = uncertain && imageContentStatus === 'shrimp'
      ? (data.candidate_species || (data.species !== 'Chưa xác định' ? data.species : undefined)) : undefined;
    const description = rejected ? 'Không phát hiện tôm trong ảnh. Vui lòng tải ảnh có tôm.'
      : imageContentStatus !== 'shrimp' ? 'Chưa xác định ảnh có tôm hay không. Vui lòng chọn ảnh có tôm nhìn rõ.'
      : uncertain ? `Chưa đủ độ tin cậy để kết luận.${candidateSpecies ? ` Gợi ý: ${candidateSpecies} (${confidence}%, ngưỡng ${threshold}%).` : ''} Hãy chụp lại ảnh rõ hơn.` : data.description;
    const sign = data.abnormalities;
    const assessed = !uncertain && data.class_id === 'tom_su' && sign?.assessed === true &&
      sign.model_version === 'tiger_signs_v5' &&
      ['black_gill', 'white_spot_like', 'yellow_head_like', 'no_visible_target_sign'].includes(sign.visual_sign) &&
      typeof sign.health_summary === 'string' && sign.health_summary.trim().length > 0;
    const abnormalDetected = assessed && sign.visual_sign !== 'no_visible_target_sign';
    const alerts = abnormalDetected ? [sign.health_summary] : [];
    const signDetails = Array.isArray(sign?.details)
      ? sign.details.filter((detail: unknown): detail is string => typeof detail === 'string') : [];
    return {
      success: true,
      identificationStatus: rejected ? 'no_shrimp' : uncertain ? 'uncertain' : 'identified',
      speciesId: !uncertain && typeof data.class_id === 'string' ? data.class_id : undefined,
      imageContentStatus,
      candidateSpecies,
      classificationThreshold: threshold,
      species: rejected ? 'Không phát hiện tôm' : uncertain ? 'Chưa xác định' : data.species,
      scientificName: rejected ? 'Không áp dụng' : uncertain ? 'Chưa xác định' : (data.scientific_name || data.scientificName || 'Chưa xác định'),
      confidence,
      description,
      commercialGrade: 'Chưa đánh giá',
      healthStatus: 'Chưa đánh giá',
      abnormalDetected,
      alerts,
      modelStatus: [data.model_status || defaultStatus, data.model_version, data.species_adapter_version].filter(Boolean).join(':'),
      processingTime: data.processing_time || data.processingTime,
      imageDimensions: data.image_dimensions || data.imageDimensions,
      analyzedAt: new Date().toISOString(),
      colorAnalysis: {
        assessed: imageContentStatus === 'shrimp' && data.color_analysis?.assessed === true &&
          data.color_analysis?.status === 'observed_experimental' && typeof data.color_analysis?.dominant_color === 'string',
        bodyPolygon: imageContentStatus === 'shrimp' && Array.isArray(data.color_analysis?.body_polygon) &&
          data.color_analysis.body_polygon.length >= 3 && data.color_analysis.body_polygon.length <= 1000 &&
          data.color_analysis.body_polygon.every((p: any) => Array.isArray(p) && p.length === 2 && p.every((v: any) => typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 1))
          ? data.color_analysis.body_polygon : undefined,
        method: typeof data.color_analysis?.method === 'string' ? data.color_analysis.method : undefined,
        status: 'unassessed',
        dominantColor: 'Chưa đánh giá',
        shellTransparency: 'Chưa đánh giá',
        description: typeof data.color_analysis?.description === 'string' ? data.color_analysis.description : 'Chưa phân tích màu vùng thân.',
        ...(imageContentStatus === 'shrimp' && data.color_analysis?.assessed === true &&
          data.color_analysis?.status === 'observed_experimental' && typeof data.color_analysis?.dominant_color === 'string' ? {
            status: 'observed_experimental',
            dominantColor: data.color_analysis.dominant_color,
            dominantHex: /^#[0-9a-f]{6}$/i.test(data.color_analysis.dominant_hex ?? '') ? data.color_analysis.dominant_hex : undefined,
          } : {}),
      },
      abnormalities: {
        assessed,
        abnormalDetected,
        healthSummary: assessed ? sign.health_summary : 'Chưa đánh giá',
        alerts,
        details: (assessed || !uncertain && data.class_id === 'tom_su' && sign?.assessed === false) && signDetails.length
          ? signDetails : ['Hiện chỉ hỗ trợ phân tích dấu hiệu qua ảnh khi nhận diện được tôm sú.'],
      },
      angleGuidance: {
        needsReshoot: imageContentStatus === 'shrimp' && uncertain,
        confidence,
        threshold,
        warning: imageContentStatus !== 'shrimp' ? description : uncertain ? 'Chưa đủ độ tin cậy để kết luận loại tôm; hãy thử ảnh rõ hơn.'
          : 'Độ tin cậy chỉ áp dụng cho phân loại loại tôm; chưa đánh giá góc chụp.',
        instructions: [],
      },
    };
  }

  private getPythonPath(): string {
    const candidates = [
      path.join(process.cwd(), 'ai-engine', 'venv', 'bin', 'python'),
      path.join(process.cwd(), 'ai-engine', 'venv', 'Scripts', 'python.exe'),
      path.join(process.cwd(), 'backend', 'ai-engine', 'venv', 'Scripts', 'python.exe'),
      path.join(process.cwd(), '..', 'backend', 'ai-engine', 'venv', 'Scripts', 'python.exe'),
      path.join(__dirname, '..', '..', '..', 'ai-engine', 'venv', 'Scripts', 'python.exe'),
      path.join(__dirname, '..', '..', '..', '..', 'backend', 'ai-engine', 'venv', 'Scripts', 'python.exe'),
      'd:\\shrimpAI\\backend\\ai-engine\\venv\\Scripts\\python.exe',
    ];
    for (const c of candidates) {
      if (fs.existsSync(c)) {
        return c;
      }
    }
    return process.platform === 'win32' ? 'python' : 'python3';
  }

  private getScriptPath(): string | null {
    const candidates = [
      path.join(process.cwd(), 'ai-engine', 'scripts', 'predict.py'),
      path.join(process.cwd(), 'backend', 'ai-engine', 'scripts', 'predict.py'),
      path.join(process.cwd(), '..', 'backend', 'ai-engine', 'scripts', 'predict.py'),
      path.join(__dirname, '..', '..', '..', 'ai-engine', 'scripts', 'predict.py'),
      path.join(__dirname, '..', '..', '..', '..', 'backend', 'ai-engine', 'scripts', 'predict.py'),
      'd:\\shrimpAI\\backend\\ai-engine\\scripts\\predict.py',
    ];
    for (const c of candidates) {
      if (fs.existsSync(c)) {
        return c;
      }
    }
    return null;
  }

  private runPythonScript(
    pythonBin: string, scriptPath: string, imagePath: string, flags: string[] = [], timeoutMs = 60_000,
  ): Promise<any> {
    return new Promise((resolve, reject) => {
      const pyProcess = spawn(pythonBin, [scriptPath, imagePath, ...flags], { windowsHide: true });
      const timeout = setTimeout(() => {
        pyProcess.kill();
        reject(new Error(`Quá thời gian chờ mô hình AI (${timeoutMs / 1000} giây)`));
      }, timeoutMs);
      let output = '';
      let error = '';

      pyProcess.stdout.setEncoding('utf8').on('data', (data: string) => {
        output += data;
      });

      pyProcess.stderr.on('data', (data) => {
        error += data.toString();
      });

      pyProcess.on('close', (code) => {
        clearTimeout(timeout);
        if (code === 0) {
          try {
            resolve(JSON.parse(output.trim()));
          } catch {
            reject(new Error(`Lỗi parse kết quả JSON: ${output}`));
          }
        } else {
          reject(new Error(error || `Python exited with code ${code}`));
        }
      });

      pyProcess.on('error', (err) => {
        clearTimeout(timeout);
        reject(err);
      });
    });
  }

  private detectImageMime(file: UploadedFileParam): string {
    const sig = file.buffer.subarray(0, 12).toString('hex');
    if (sig.startsWith('ffd8ff')) return 'image/jpeg';
    if (sig.startsWith('89504e470d0a1a0a')) return 'image/png';
    if (sig.startsWith('52494646') && sig.endsWith('57454250')) return 'image/webp';
    return ['image/jpeg', 'image/png', 'image/webp'].includes(file.mimetype)
      ? file.mimetype
      : 'image/jpeg';
  }

  /**
   * Gọi Google Gemini Vision và parse JSON đầu ra với danh sách model dự phòng.
   */
  private async callGeminiVisionJson(
    file: UploadedFileParam,
    promptText: string,
  ): Promise<{ model: string; parsed: any } | null> {
    if (process.env.SHRIMP_GEMINI_VISION_FALLBACK?.trim() !== 'true') {
      return null;
    }

    const apiKey = process.env.GEMINI_API_KEY?.trim();
    if (!apiKey || apiKey.length < 10) {
      this.logger?.warn?.('Không tìm thấy GEMINI_API_KEY để chạy Cloud Vision fallback.');
      return null;
    }

    const legacyBrokenModels = new Set(['gemini-3.8-flash', 'gemini-2.5-flash', 'gemini-1.5-flash']);
    const preferredModel = (process.env.GEMINI_MODEL || '').trim();
    const modelsToTry = [
      ...(preferredModel && !legacyBrokenModels.has(preferredModel) ? [preferredModel] : []),
      'gemini-2.5-flash-lite',
      'gemini-3.5-flash-lite',
      'gemini-flash-lite-latest',
      'gemini-3.1-flash-lite',
      ...(preferredModel && legacyBrokenModels.has(preferredModel) ? [preferredModel] : []),
    ];
    const uniqueModels = [...new Set(modelsToTry)];
    const base64Data = file.buffer.toString('base64');
    const mimeType = this.detectImageMime(file);

    for (const model of uniqueModels) {
      try {
        this.logger?.log?.(`[Cloud Vision] Đang phân tích ảnh tôm qua Google Gemini Vision (${model})...`);
        const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`;

        const payload = {
          contents: [
            {
              parts: [
                { text: promptText },
                {
                  inline_data: {
                    mime_type: mimeType,
                    data: base64Data,
                  },
                },
              ],
            },
          ],
          generationConfig: {
            temperature: 0.1,
            maxOutputTokens: 2048,
            responseMimeType: 'application/json',
          },
        };

        const res = await fetch(url, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'x-goog-api-key': apiKey,
          },
          body: JSON.stringify(payload),
          signal: AbortSignal.timeout(30000),
        });

        if (!res.ok) {
          const errBody = await res.text();
          this.logger?.warn?.(`Gemini Vision (${model}) trả về lỗi ${res.status}: ${errBody}`);
          continue;
        }

        const data = (await res.json()) as any;
        const textContent = data?.candidates?.[0]?.content?.parts?.[0]?.text;
        if (!textContent) continue;

        const cleanJson = textContent.replace(/^```json\s*/i, '').replace(/```\s*$/i, '').trim();
        const jsonMatch = cleanJson.match(/\{[\s\S]*\}/);
        const parsed = JSON.parse(jsonMatch ? jsonMatch[0] : cleanJson);
        return { model, parsed };
      } catch (geminiErr: any) {
        this.logger?.warn?.(`Thử Gemini Vision với model ${model} gặp lỗi: ${geminiErr.message}`);
      }
    }

    return null;
  }

  private normalizeGeminiBox(rawBox: unknown): ShrimpDetectionDto['box'] | null {
    if (!Array.isArray(rawBox) || rawBox.length !== 4) return null;
    const nums = rawBox.map(Number);
    if (nums.some((n) => !Number.isFinite(n) || n < 0)) return null;

    // Gemini object detection returns [ymin, xmin, ymax, xmax] in 0..1000.
    const scale = Math.max(...nums) > 1 ? 1000 : 1;
    const clamp = (v: number) => Math.max(0, Math.min(1, v / scale));
    const [ymin, xmin, ymax, xmax] = nums.map(clamp);
    const box: ShrimpDetectionDto['box'] = [xmin, ymin, xmax, ymax];
    return this.isGroupBox(box) ? box : null;
  }

  /**
   * Cloud Fallback cho ảnh có nhiều cá thể tôm bằng Google Gemini Vision.
   */
  private async analyzeGroupWithGeminiVision(
    file: UploadedFileParam,
  ): Promise<ShrimpGroupResultDto | null> {
    const promptText = `Bạn là AI nhận diện nhiều cá thể tôm trong ảnh của shrimpAI.
Hãy đếm và xác định vị trí từng con tôm/tôm hùm/tôm tít/tép nhìn thấy rõ trong ảnh, trả về JSON THUẦN TÚY (không markdown) theo đúng cấu trúc:
{
  "shrimp_count": số nguyên >= 0,
  "detections": [
    {
      "species_id": "the_chan_trang" | "tom_su" | "tom_cang_xanh" | "tom_dat" | "tom_hum" | "tom_hum_dat" | "tom_tit" | "tep_kieng" | "unknown",
      "box_2d": [ymin, xmin, ymax, xmax]
    }
  ]
}
Quy tắc:
- box_2d gồm 4 số nguyên trong khoảng [0, 1000]: [trên, trái, dưới, phải].
- Chỉ liệt kê mỗi cá thể tôm một lần, không bịa nếu ảnh không có tôm (khi đó shrimp_count = 0, detections = []).`;

    const response = await this.callGeminiVisionJson(file, promptText);
    if (!response) return null;

    const { parsed } = response;
    const rawDetections = Array.isArray(parsed?.detections) ? parsed.detections : [];
    const detections: ShrimpDetectionDto[] = [];
    const unidentifiedBoxes: ShrimpDetectionDto['box'][] = [];

    for (const item of rawDetections) {
      const box = this.normalizeGeminiBox(item?.box_2d ?? item?.box);
      if (!box) continue;
      const speciesId = typeof item?.species_id === 'string' ? item.species_id.trim() : '';
      const species = GROUP_SPECIES_LABELS.get(speciesId);
      if (species) {
        detections.push({ speciesId, species, box });
      } else {
        unidentifiedBoxes.push(box);
      }
    }

    const reportedCount =
      Number.isInteger(parsed?.shrimp_count) && parsed.shrimp_count >= 0
        ? parsed.shrimp_count
        : detections.length + unidentifiedBoxes.length;
    const unidentifiedCount = Math.max(
      unidentifiedBoxes.length,
      reportedCount - detections.length,
    );

    return {
      detections,
      unidentifiedCount,
      ...(unidentifiedBoxes.length ? { unidentifiedBoxes } : {}),
    };
  }

  /**
   * Cloud Fallback: Phân tích hình ảnh tôm bằng Google Gemini Multimodal Vision API
   * Tự động kích hoạt khi môi trường không có FastAPI / Python cục bộ (máy chủ Render, Vercel...)
   */
  private async analyzeWithGeminiVision(file: UploadedFileParam): Promise<ShrimpResultDto | null> {
    const promptText = `Bạn là Trợ lý AI Giám định Thị giác & Bệnh học Tôm chuyên nghiệp của shrimpAI (Việt Nam).
Hãy quan sát và phân tích thật kỹ hình ảnh được cung cấp và trả về kết quả định dạng JSON THUẦN TÚY (không markdown block, không chú thích ngoài JSON) theo đúng cấu trúc sau:

{
  "is_shrimp": true hoặc false (ảnh có chứa cá thể tôm thật hay không),
  "species_id": "the_chan_trang" hoặc "tom_su" hoặc "tom_cang_xanh" hoặc "tom_hum" hoặc "tom_tit" hoặc "tom_dat" hoặc "tom_hum_dat" hoặc "tep_kieng" hoặc "unknown",
  "species_name": "Tên tiếng Việt chuẩn: Tôm thẻ chân trắng / Tôm sú / Tôm càng xanh / Tôm hùm / Tôm tít (Bề bề) / Tôm đất / Tôm hùm đất (Crawfish) / Tép cảnh (Cherry Shrimp)",
  "scientific_name": "Tên khoa học quốc tế (ví dụ: Litopenaeus vannamei, Penaeus monodon, Macrobrachium rosenbergii...)",
  "confidence": số thực từ 75.0 đến 98.5 (độ tự tin nhận diện %),
  "description": "Mô tả nhận xét sinh học, hình thái, chân bơi, đuôi, vỏ của mẫu tôm trong ảnh",
  "commercial_grade": "Loại 1 (Xuất khẩu)" hoặc "Đạt chuẩn thương phẩm" hoặc "Tôm loại 2",
  "health_status": "Khỏe mạnh" hoặc "Cần theo dõi" hoặc "Dấu hiệu bất thường",
  "has_abnormalities": true hoặc false,
  "visual_sign": "no_visible_target_sign" hoặc "black_gill" hoặc "white_spot_like" hoặc "yellow_head_like",
  "health_summary": "Tóm tắt ngắn gọn tình trạng sức khỏe vỏ, mang, gan tụy, ruột tôm",
  "alerts": ["Cảnh báo cụ thể nếu phát hiện bệnh, ví dụ: 'Nghi ngờ dấu hiệu đốm trắng WSSV' hoặc mảng rỗng [] nếu tôm bình thường"],
  "color_profile": {
    "dominant_color": "Mô tả màu vỏ thực tế (ví dụ: Trắng xám trong suốt, Xanh đen sọc vàng, Xanh ngọc...)",
    "dominant_hex": "Mã màu hex xấp xỉ (ví dụ: #3E8E7E, #2F4F4F, #D8D8D8)",
    "shell_transparency": "Vỏ bóng trong suốt" hoặc "Vỏ dày bóng" hoặc "Vỏ đục"
  }
}`;

    const response = await this.callGeminiVisionJson(file, promptText);
    if (!response) return null;

    const { model, parsed } = response;
    const isShrimp = Boolean(parsed.is_shrimp);
    const confidence = Math.min(99, Math.max(70, Number(parsed.confidence) || 88));
    const abnormalDetected = Boolean(parsed.has_abnormalities);
    const alerts: string[] = Array.isArray(parsed.alerts) ? parsed.alerts.filter((a: any) => typeof a === 'string') : [];

    if (!isShrimp) {
      return {
        success: true,
        imageContentStatus: 'no_shrimp',
        identificationStatus: 'no_shrimp',
        species: 'Không phát hiện tôm',
        scientificName: 'Không áp dụng',
        confidence: 90,
        classificationThreshold: 80,
        description: parsed.description || 'Không phát hiện tôm trong ảnh. Vui lòng tải ảnh có tôm nhìn rõ.',
        commercialGrade: 'Chưa đánh giá',
        healthStatus: 'Chưa đánh giá',
        abnormalDetected: false,
        alerts: [],
        analyzedAt: new Date().toISOString(),
        modelStatus: `GEMINI_VISION_AI (${model})`,
        processingTime: '1.2s',
        imageDimensions: 'Auto',
        angleGuidance: {
          needsReshoot: true,
          confidence: 90,
          threshold: 80,
          warning: 'Không phát hiện tôm trong ảnh. Vui lòng tải ảnh có tôm.',
          instructions: [],
        },
      };
    }

    const species = parsed.species_name || 'Tôm thẻ chân trắng';
    const scientificName = parsed.scientific_name || 'Litopenaeus vannamei';
    const healthStatus = parsed.health_status || (abnormalDetected ? 'Cần theo dõi' : 'Khỏe mạnh');
    const dominantColor = parsed.color_profile?.dominant_color || 'Tự nhiên';
    const dominantHex = /^#[0-9a-f]{6}$/i.test(parsed.color_profile?.dominant_hex ?? '')
      ? parsed.color_profile.dominant_hex
      : '#4A7C59';
    const shellTransparency = parsed.color_profile?.shell_transparency || 'Bình thường';
    const healthSummary = parsed.health_summary || (abnormalDetected ? 'Phát hiện dấu hiệu cần chú ý trên mẫu tôm.' : 'Mẫu tôm trong ảnh phát triển bình thường, vỏ sáng, mang sạch.');

    return {
      success: true,
      imageContentStatus: 'shrimp',
      identificationStatus: 'identified',
      species,
      scientificName,
      confidence,
      classificationThreshold: 80,
      description: parsed.description || `Đã nhận diện thành công mẫu ${species} qua mô hình thị giác AI.`,
      commercialGrade: parsed.commercial_grade || 'Đạt chuẩn thương phẩm',
      healthStatus,
      abnormalDetected,
      alerts: abnormalDetected && alerts.length ? alerts : abnormalDetected ? [healthSummary] : [],
      modelStatus: `GEMINI_VISION_CLOUD (${model})`,
      processingTime: '1.5s',
      imageDimensions: 'Auto',
      analyzedAt: new Date().toISOString(),
      colorAnalysis: {
        assessed: true,
        status: 'observed_experimental',
        dominantColor,
        dominantHex,
        shellTransparency,
        description: `Sắc tố vỏ thân: ${dominantColor}. Độ trong vỏ: ${shellTransparency}.`,
      },
      abnormalities: {
        assessed: true,
        abnormalDetected,
        healthSummary,
        alerts: abnormalDetected && alerts.length ? alerts : abnormalDetected ? [healthSummary] : [],
        details: alerts.length ? alerts : [healthSummary],
      },
      angleGuidance: {
        needsReshoot: false,
        confidence,
        threshold: 80,
        warning: 'Độ tin cậy chỉ áp dụng cho phân loại loại tôm; chưa đánh giá góc chụp.',
        instructions: [],
      },
    };
  }

  getSupportedSpecies() {
    return [
      {
        id: 'the_chan_trang',
        name: 'Tôm thẻ chân trắng',
        scientificName: 'Litopenaeus vannamei',
        description: 'Vỏ mỏng trong suốt, chân bơi màu trắng hơi vàng nhạt.',
        typicalSize: '25 - 35 con/kg',
      },
      {
        id: 'tom_su',
        name: 'Tôm sú',
        scientificName: 'Penaeus monodon',
        description: 'Vỏ dày, có sọc vân đen vàng hoặc đen nâu đặc trưng.',
        typicalSize: '12 - 18 con/kg',
      },
      {
        id: 'tom_cang_xanh',
        name: 'Tôm càng xanh',
        scientificName: 'Macrobrachium rosenbergii',
        description: 'Cặp càng màu xanh dương dài, thân xanh lục nhạt.',
        typicalSize: '8 - 12 con/kg',
      },
    ];
  }
}
