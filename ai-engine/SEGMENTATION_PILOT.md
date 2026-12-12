# Bộ segmentation thử nghiệm pilot_v1

Cập nhật 2026-11-07 sau khi người dùng yêu cầu tiếp tục vẽ và chọn ảnh rõ.

## Đã làm

- Rà soát 90 ảnh lô đầu và 90 ứng viên bổ sung từ tập **train** phân loại.
- Giữ 20/24 nhãn nháp cũ sau rà soát; loại 4 ảnh có đường biên khó xác định.
- Bổ sung 13 ảnh mới và vẽ polygon thân tôm cho từng ảnh.
- Xem lại toàn bộ 33 ảnh có đường bao; kiểm tra định dạng polygon và hash.
- Không dùng tập val/test phân loại hoặc ghi đè ảnh gốc.
- Gom thêm chuỗi ảnh cùng bể và các góc chụp tôm đang treo vào cùng group.
- Chia tập theo nhóm và kiểm tra không có ảnh trùng/gần trùng theo thuật toán
  hiện tại nằm chéo các tập.

| Tập | Ảnh | Polygon thân tôm |
| --- | ---: | ---: |
| Train | 23 | 23 |
| Validation | 5 | 5 |
| Test | 5 | 5 |

Dataset đóng băng: `segmentation/datasets/pilot_v1/`.
Ảnh xem đường viền: `segmentation/annotation_batch_001/assistant_drafts/pilot_review/`.
Gói dữ liệu: `segmentation/annotation_batch_001/assistant_drafts/segmentation_pilot_v1.zip`.

## Nguồn nhãn và giới hạn

Các polygon do trợ lý vẽ từ quan sát hình ảnh, có kiểm tra overlay. Manifest ghi
`reviewer=assistant_visual_review` và `label_source=assistant_visual_polygon`.
`reviewed=yes` ở đây xác nhận bước rà soát trực quan của trợ lý, **không có nghĩa
con người/chuyên gia đã xác nhận nhãn chuẩn**. Tài liệu nhãn nháp 24 ảnh trước đó
đã được thay thế bằng lựa chọn 33 ảnh của pilot này; những nhãn cũ bị loại vẫn giữ
ở lô nguồn nhưng không nằm trong dataset pilot.

Đây là dữ liệu thử quy trình, chưa phải bộ chuẩn đánh giá sản phẩm. Tất cả ảnh
được chọn hiện có một cá thể; chưa có negative, ảnh nhiều cá thể hoặc đủ điều kiện
camera triển khai. Một số nguồn là ảnh sản phẩm/ảnh mạng. Polygon còn là xấp xỉ
trực quan, cần rà soát chuyên môn nếu dùng để công bố kết quả hay đo hình thái.
Tập val/test chỉ 5 ảnh mỗi tập, không đủ để kết luận chất lượng tổng quát.

## Bước tiếp theo: train thử

```powershell
cd D:\shrimpAI\backend\ai-engine
.\venv\Scripts\python.exe scripts/segmentation_data.py validate --data segmentation/datasets/pilot_v1
.\venv\Scripts\python.exe scripts/segmentation_model.py train --data segmentation/datasets/pilot_v1 --output models/segmentation_pilot_v1 --epochs 50 --batch 4 --imgsz 640 --device cpu --allow-assistant-labels
```

Cờ `--allow-assistant-labels` xác nhận đây là lần train thử trên nhãn trợ lý hỗ trợ,
không được tự coi là nhãn chuyên gia. Script mặc định chặn loại dataset này nếu
không có cờ. Base `yolov8n-seg.pt` có thể cần tải lần đầu.

Sau khi train, checkpoint nằm tại
`models/segmentation_pilot_v1/shrimp_segment_best.pt`. Không thay model phân loại
đang phục vụ. Trước tiên xem mask trên ảnh và đánh giá validation:

```powershell
.\venv\Scripts\python.exe scripts/segmentation_model.py evaluate --data segmentation/datasets/pilot_v1 --checkpoint models/segmentation_pilot_v1/shrimp_segment_best.pt --split val --output models/segmentation_pilot_v1/validation_evaluation
```

Xem cả ảnh overlay, lỗi dính nền, cắt thân và đếm thiếu/thừa. Không dùng test để
chọn epoch/threshold. Chưa bật đếm/đo trong ứng dụng chỉ vì train đã hoàn tất.

## Để hoàn thiện phần 4 sau lần thử

1. Bổ sung ảnh chụp thực tế có 2–10 con tách rời, sau đó các mức chạm/che khuất;
   tất cả cá thể nhìn rõ đều phải có nhãn riêng.
2. Bổ sung negative đã xác nhận: khay trống, bàn tay, thước và vật dễ nhầm.
3. Ghi `group_id` theo lượt chụp/video/cá thể, rồi tạo phiên bản dữ liệu mới.
4. Kiểm chứng mask và sai số đếm trên ảnh thực tế mới trước khi tích hợp API/UI.
5. Đo cm/khối lượng/đồng đều cần quy trình hiệu chuẩn và đánh giá riêng; pilot này
   không tạo các số đo đó.
