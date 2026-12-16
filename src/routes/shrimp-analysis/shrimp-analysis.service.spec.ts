import { ServiceUnavailableException } from '@nestjs/common';
import { ShrimpAnalysisService } from './shrimp-analysis.service';

jest.mock('fs', () => ({ ...jest.requireActual('fs'), unlinkSync: jest.fn(), writeFileSync: jest.fn() }));
jest.mock('../shared/prisma/prisma.service', () => ({ PrismaService: class { } }));

describe('Shrimp analysis failure contract', () => {
  describe('automatic analysis', () => {
    const file = { buffer: Buffer.from('image'), originalname: 'photo.jpg', mimetype: 'image/jpeg', size: 5 };
    const tiger = { speciesId: 'tom_su', species: 'Tôm sú', box: [.1, .2, .4, .3] };
    const whiteleg = { speciesId: 'the_chan_trang', species: 'Tôm thẻ chân trắng', box: [.5, .3, .9, .6] };

    it.each([
      { detections: [tiger, whiteleg], unidentifiedCount: 0 },
      { detections: [tiger, { ...tiger, box: whiteleg.box }], unidentifiedCount: 0 },
      { detections: [tiger], unidentifiedCount: 1 },
      { detections: [], unidentifiedCount: 2 },
    ])('uses the group result when multiple individuals are detected (%j)', async (group) => {
      const create = jest.fn().mockResolvedValue({});
      const service: ShrimpAnalysisService = Object.assign(Object.create(ShrimpAnalysisService.prototype), {
        analyzeGroup: jest.fn().mockResolvedValue(group),
        analyze: jest.fn(),
        prisma: { shrimpAnalysis: { create } },
      });

      await expect(service.analyzeAuto(file, 'user-id')).resolves.toEqual({
        mode: 'group', result: { ...group, id: expect.any(String) },
      });
      expect(create).toHaveBeenCalledTimes(1);
      expect(create).toHaveBeenCalledWith({ data: expect.objectContaining({
        userId: 'user-id',
        groupResult: group,
        groupImage: { create: { mimeType: 'image/jpeg', data: new Uint8Array(file.buffer) } },
      }) });
      expect(service.analyze).not.toHaveBeenCalled();
    });

    it.each([
      { detections: [tiger], unidentifiedCount: 0 },
      { detections: [], unidentifiedCount: 1 },
      { detections: [], unidentifiedCount: 0 },
    ])('uses the existing analysis and history path for at most one individual (%j)', async (group) => {
      const result = { success: true };
      const service: ShrimpAnalysisService = Object.assign(Object.create(ShrimpAnalysisService.prototype), {
        analyzeGroup: jest.fn().mockResolvedValue(group),
        analyze: jest.fn().mockResolvedValue(result),
      });

      await expect(service.analyzeAuto(file, 'user-id')).resolves.toEqual({ mode: 'single', result });
      expect(service.analyze).toHaveBeenCalledWith(file, 'user-id');
    });

    it('falls back to single analysis when group detection is unavailable', async () => {
      const result = { success: true };
      const service: ShrimpAnalysisService = Object.assign(Object.create(ShrimpAnalysisService.prototype), {
        analyzeGroup: jest.fn().mockRejectedValue(new ServiceUnavailableException('unavailable')),
        analyze: jest.fn().mockResolvedValue(result),
        logger: { warn: jest.fn() },
      });

      await expect(service.analyzeAuto(file, 'user-id')).resolves.toEqual({ mode: 'single', result });
      expect(service.analyze).toHaveBeenCalledWith(file, 'user-id');
    });
  });

  it('does not send images to Gemini by default when the Python engine is unavailable', async () => {
    const { SHRIMP_GEMINI_VISION_FALLBACK: _fallback, ...otherEnv } = process.env;
    const env = jest.replaceProperty(process, 'env', {
      ...otherEnv,
      GEMINI_API_KEY: 'test-gemini-api-key-12345',
    });
    const service = Object.assign(Object.create(ShrimpAnalysisService.prototype), {
      pythonApiUrl: 'http://127.0.0.1:8000',
      logger: { warn: jest.fn() },
      getScriptPath: jest.fn().mockReturnValue(null),
    }) as ShrimpAnalysisService;
    const fetchMock = jest.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(null, { status: 503 }));

    try {
      await expect(service.analyzeGroup({
        buffer: Buffer.from('image'),
        originalname: 'basket.jpg',
        mimetype: 'image/jpeg',
        size: 5,
      })).rejects.toBeInstanceOf(ServiceUnavailableException);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(fetchMock.mock.calls[0][0]).toBe('http://127.0.0.1:8000/predict-group');
    } finally {
      fetchMock.mockRestore();
      env.restore();
    }
  });

  it('falls back to Gemini Vision for multi-shrimp detection when explicitly enabled', async () => {
    const env = jest.replaceProperty(process, 'env', {
      ...process.env,
      SHRIMP_GEMINI_VISION_FALLBACK: 'true',
      GEMINI_API_KEY: 'test-gemini-api-key-12345',
      GEMINI_MODEL: 'gemini-2.5-flash-lite',
    });
    const service = Object.assign(Object.create(ShrimpAnalysisService.prototype), {
      pythonApiUrl: 'http://127.0.0.1:8000',
      logger: { debug: jest.fn(), log: jest.fn(), warn: jest.fn() },
      getScriptPath: jest.fn().mockReturnValue(null),
    }) as ShrimpAnalysisService;

    const fetchMock = jest.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/predict-group')) {
        throw new Error('connect ECONNREFUSED');
      }
      return new Response(
        JSON.stringify({
          candidates: [
            {
              content: {
                parts: [
                  {
                    text: JSON.stringify({
                      shrimp_count: 3,
                      detections: [
                        { species_id: 'tom_su', box_2d: [200, 100, 300, 400] },
                        { species_id: 'the_chan_trang', box_2d: [300, 500, 600, 900] },
                        { species_id: 'unknown', box_2d: [500, 100, 800, 200] },
                      ],
                    }),
                  },
                ],
              },
            },
          ],
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    });

    try {
      const result = await service.analyzeGroup({
        buffer: Buffer.from('image'),
        originalname: 'basket.jpg',
        mimetype: 'image/jpeg',
        size: 5,
      });

      expect(result).toEqual({
        detections: [
          { speciesId: 'tom_su', species: 'Tôm sú', box: [0.1, 0.2, 0.4, 0.3] },
          { speciesId: 'the_chan_trang', species: 'Tôm thẻ chân trắng', box: [0.5, 0.3, 0.9, 0.6] },
        ],
        unidentifiedCount: 1,
        unidentifiedBoxes: [[0.1, 0.5, 0.2, 0.8]],
      });
    } finally {
      fetchMock.mockRestore();
      env.restore();
    }
  });

  it('returns all identified individuals and their boxes in a single group analysis', async () => {
    const service: ShrimpAnalysisService = Object.assign(Object.create(ShrimpAnalysisService.prototype), {
      pythonApiUrl: 'http://localhost:8000',
    });
    const fetchMock = jest.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(JSON.stringify({
      success: true,
      detections: [
        { species_id: 'tom_su', species: 'Tôm sú', box: [.1, .2, .4, .3] },
        { species_id: 'the_chan_trang', species: 'Tôm thẻ chân trắng', box: [.5, .3, .9, .6] },
      ],
      unidentified_count: 1,
      unidentified_boxes: [[.1, .5, .2, .8]],
    })));
    try {
      await expect(service.analyzeGroup({
        buffer: Buffer.from('image'), originalname: 'group.jpg', mimetype: 'image/jpeg', size: 5,
      })).resolves.toEqual({
        detections: [
          { speciesId: 'tom_su', species: 'Tôm sú', box: [.1, .2, .4, .3] },
          { speciesId: 'the_chan_trang', species: 'Tôm thẻ chân trắng', box: [.5, .3, .9, .6] },
        ],
        unidentifiedCount: 1,
        unidentifiedBoxes: [[.1, .5, .2, .8]],
      });
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(fetchMock.mock.calls[0][0]).toEqual(expect.stringContaining('/predict-group'));
    } finally {
      fetchMock.mockRestore();
    }
  });

  it('sends predictions to the configured remote engine', async () => {
    const env = jest.replaceProperty(process, 'env', {
      ...process.env,
      SHRIMP_AI_ENGINE_URL: ' http://shrimp-engine:10000/ ',
    });
    const fetchMock = jest.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true,
      json: async () => ({
        success: true,
        analysis_contract_version: 6,
        species: 'Tom su',
        confidence: 91,
        image_content_status: 'shrimp',
      }),
    } as Response);
    try {
      const service = new ShrimpAnalysisService({} as never);
      await service.analyze({
        buffer: Buffer.from('image'),
        originalname: 'shrimp.jpg',
        mimetype: 'image/jpeg',
        size: 5,
      });
      expect(fetchMock).toHaveBeenCalledWith(
        'http://shrimp-engine:10000/predict',
        expect.objectContaining({ method: 'POST' }),
      );
    } finally {
      fetchMock.mockRestore();
      env.restore();
    }
  });

  it('falls back to the current script when a running Python server returns the old contract', async () => {
    const service = Object.create(ShrimpAnalysisService.prototype) as any;
    service.saveImageFile = jest.fn().mockReturnValue({ relativeUrl: '/image/test.jpg', savedFilename: 'test.jpg' });
    service.pythonApiUrl = 'http://localhost:8000';
    service.logger = { warn: jest.fn(), debug: jest.fn() };
    service.getScriptPath = jest.fn().mockReturnValue(__filename);
    service.getPythonPath = jest.fn().mockReturnValue('python');
    service.runPythonScript = jest.fn().mockResolvedValue({
      success: true, species: 'Tôm sú', confidence: 91, image_content_status: 'shrimp',
    });
    const fetchMock = jest.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true, json: async () => ({ success: true, analysis_contract_version: 5, species: 'Tôm sú', confidence: 91, image_content_status: 'shrimp' }),
    } as Response);
    try {
      const result = await service.analyze({ buffer: Buffer.from('image'), originalname: 'shrimp.jpg', mimetype: 'image/jpeg', size: 5 });
      expect(service.runPythonScript).toHaveBeenCalled();
      expect(result.imageContentStatus).toBe('shrimp');
      expect(result.identificationStatus).toBe('identified');
      expect(service.logger.warn).toHaveBeenCalledWith(expect.stringContaining('phiên bản cũ'));
    } finally { fetchMock.mockRestore(); }
  });
  it('saves uncertain predictions under unknown rather than the candidate species', async () => {
    const service = Object.create(ShrimpAnalysisService.prototype) as any;
    service.saveImageFile = jest.fn().mockReturnValue({ relativeUrl: '/image/test.jpg', savedFilename: 'test.jpg' });
    service.pythonApiUrl = 'http://localhost:8000';
    service.logger = { log: jest.fn() };
    service.prisma = { shrimpAnalysis: { create: jest.fn().mockResolvedValue({ id: 'saved-id' }) } };
    const fetchMock = jest.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true, json: async () => ({ success: true, analysis_contract_version: 6, species: 'Tôm sú', confidence: 35, image_content_status: 'shrimp' }),
    } as Response);
    try {
      const result = await service.analyze({ buffer: Buffer.from('image'), originalname: 'tom_su.jpg', mimetype: 'image/jpeg', size: 5 }, 'user-id');
      expect(result.id).toBe('saved-id');
      expect(service.prisma.shrimpAnalysis.create).toHaveBeenCalledWith(expect.objectContaining({
        data: expect.objectContaining({ species: 'Chưa xác định', healthStatus: 'Chưa đánh giá', description: expect.stringContaining('Gợi ý: Tôm sú') }),
      }));
    } finally { fetchMock.mockRestore(); }
  });
  it('rejects failed inference without saving a fabricated history item', async () => {
    const service = Object.create(ShrimpAnalysisService.prototype) as any;
    service.saveImageFile = jest.fn().mockReturnValue({
      relativeUrl: '/shrimp-analysis/image/test.jpg', savedFilename: 'test.jpg',
    });
    service.uploadsDir = 'test-uploads';
    service.pythonApiUrl = 'http://localhost:8000';
    service.getScriptPath = jest.fn().mockReturnValue(null);
    service.getPythonPath = jest.fn().mockReturnValue('python');
    service.prisma = { shrimpAnalysis: { create: jest.fn() } };
    const fetchMock = jest.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true, json: async () => ({ success: false, error: 'Model unavailable' }),
    } as Response);
    try {
      await expect(service.analyze({
        buffer: Buffer.from('invalid image'), originalname: 'tom_su.jpg',
        mimetype: 'image/jpeg', size: 13,
      }, 'user-id')).rejects.toBeInstanceOf(ServiceUnavailableException);
      expect(service.prisma.shrimpAnalysis.create).not.toHaveBeenCalled();
    } finally {
      fetchMock.mockRestore();
    }
  });

  it('does not invent healthy status or commercial grade for missing fields', () => {
    const service = Object.create(ShrimpAnalysisService.prototype) as any;
    const result = service.mapToResultDto({ species: 'Tôm sú', confidence: 82 }, 'TEST');
    expect(result.healthStatus).toBe('Chưa đánh giá');
    expect(result.commercialGrade).toBe('Chưa đánh giá');
    expect(result.sizeMetrics).toBeUndefined();
    expect(result.uniformity).toBeUndefined();
  });

  it('exposes the visual finding only for identified tiger shrimp', () => {
    const service = Object.create(ShrimpAnalysisService.prototype) as any;
    const data = {
      species: 'Tôm sú', class_id: 'tom_su', confidence: 95.4, image_content_status: 'shrimp',
      abnormalities: {
        assessed: true, model_version: 'tiger_signs_v5', visual_sign: 'black_gill',
        health_summary: 'Bệnh đen mang (dự đoán qua ảnh)', details: ['Kết quả thử nghiệm qua ảnh.'],
      },
    };
    const result = service.mapToResultDto(data, 'TEST');
    expect(result.abnormalities).toMatchObject({ assessed: true, healthSummary: 'Bệnh đen mang (dự đoán qua ảnh)' });
    expect(result.alerts).toEqual(['Bệnh đen mang (dự đoán qua ảnh)']);
    expect(result.healthStatus).toBe('Chưa đánh giá');
    expect(service.mapToResultDto({ ...data, confidence: 35 }, 'TEST').abnormalities.assessed).toBe(false);
    expect(service.mapToResultDto({ ...data, class_id: 'tom_dat' }, 'TEST').abnormalities.assessed).toBe(false);

    const control = service.mapToResultDto({
      ...data, abnormalities: {
        ...data.abnormalities, visual_sign: 'no_visible_target_sign', health_summary: 'Chưa thấy dấu hiệu mục tiêu qua ảnh',
      }
    }, 'TEST');
    expect(control.abnormalities).toMatchObject({ assessed: true, abnormalDetected: false });
    expect(control.alerts).toEqual([]);
  });

  it('does not offer shrimp suggestions before shrimp presence is checked', () => {
    const service = Object.create(ShrimpAnalysisService.prototype) as any;
    const result = service.mapToResultDto({ species: 'Tôm sú', confidence: 35 }, 'TEST');
    expect(result.species).toBe('Chưa xác định');
    expect(result.scientificName).toBe('Chưa xác định');
    expect(result.candidateSpecies).toBeUndefined();
    expect(result.identificationStatus).toBe('uncertain');
    expect(result.description).toContain('Chưa xác định ảnh có tôm');
  });

  it('preserves abstention when Python rounds a score just below the threshold', () => {
    const service = Object.create(ShrimpAnalysisService.prototype) as any;
    const result = service.mapToResultDto({
      species: 'Chưa xác định', confidence: 80, identification_status: 'uncertain',
      candidate_species: 'Tôm sú', classification_threshold: 80,
    }, 'TEST');
    expect(result.identificationStatus).toBe('uncertain');
  });

  it('rejects invalid inference and excludes unvalidated measurements', () => {
    const service = Object.create(ShrimpAnalysisService.prototype) as any;
    expect(() => service.mapToResultDto({ species: 'Tôm sú', confidence: 'invalid' }, 'TEST')).toThrow();
    const result = service.mapToResultDto({
      species: 'Tôm sú', confidence: 90, image_content_status: 'shrimp',
      health_status: 'Khỏe mạnh', size_metrics: { estimated_length_cm: '15 cm' }
    }, 'TEST');
    expect(result.identificationStatus).toBe('identified');
    expect(result.healthStatus).toBe('Chưa đánh giá');
    expect(result.sizeMetrics).toBeUndefined();
  });

  it('returns no-shrimp results without guessing a species, guiding photography or saving history', async () => {
    const service = Object.create(ShrimpAnalysisService.prototype) as any;
    service.saveImageFile = jest.fn().mockReturnValue({ relativeUrl: '/image/test.jpg', savedFilename: 'test.jpg' });
    service.uploadsDir = 'test-uploads';
    service.pythonApiUrl = 'http://localhost:8000';
    service.prisma = { shrimpAnalysis: { create: jest.fn() } };
    const fetchMock = jest.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true, json: async () => ({
        success: true, analysis_contract_version: 6, species: 'Không phát hiện tôm', confidence: 0,
        image_content_status: 'no_shrimp', identification_status: 'no_shrimp'
      }),
    } as Response);
    try {
      const result = await service.analyze({ buffer: Buffer.from('image'), originalname: 'anime.jpg', mimetype: 'image/jpeg', size: 5 }, 'user-id');
      expect(result.identificationStatus).toBe('no_shrimp');
      expect(result.candidateSpecies).toBeUndefined();
      expect(result.angleGuidance.needsReshoot).toBe(false);
      expect(result.imageUrl).toBeUndefined();
      expect(service.prisma.shrimpAnalysis.create).not.toHaveBeenCalled();
    } finally { fetchMock.mockRestore(); }
  });

  it('does not trust a high species score from a legacy server without input validation', () => {
    const service = Object.create(ShrimpAnalysisService.prototype) as any;
    const result = service.mapToResultDto({ species: 'Tôm sú', confidence: 99 }, 'TEST');
    expect(result.identificationStatus).toBe('uncertain');
    expect(result.imageContentStatus).toBe('unverified');
    expect(result.candidateSpecies).toBeUndefined();
  });
});
