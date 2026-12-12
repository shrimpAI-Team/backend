# Phần 4 — Tách từng con tôm bằng instance segmentation

> Đã có bộ 33 ảnh nhãn trợ lý hỗ trợ, được rà soát trực quan để train thử.
> Xem [SEGMENTATION_PILOT.md](SEGMENTATION_PILOT.md) cho trạng thái mới và lệnh train.
> `reviewed=yes` trong pilot ghi rõ người rà soát là trợ lý, không phải chuyên gia.

## Trạng thái hiện tại

Đã có công cụ chuẩn bị dữ liệu, nhập nhãn, kiểm tra polygon, chia tập, train,
đánh giá mask/đếm và xuất ảnh kết quả. **Chưa có model segmentation đã train** vì
chưa có nhãn polygon được con người xác nhận. Luồng phân loại đang chạy không đổi.
Không dùng contour/ngưỡng màu cũ hoặc YOLO COCO để giả làm model tách tôm.

Lô đầu tiên đã chuẩn bị tại `segmentation/annotation_batch_001/`:

- 90 ảnh: 30 tôm thẻ, 30 tôm sú, 30 tôm càng xanh.
- Chỉ lấy từ tập train phân loại đã làm sạch; không dùng val/test phân loại.
- Mỗi nhóm ảnh gần trùng lấy tối đa một ảnh.
- Ảnh chuẩn hóa hướng EXIF, lưu PNG trước khi gán nhãn. Giữ nguyên tên/kích thước.
- Đây là lô thử quy trình, chưa phải dữ liệu đại diện môi trường triển khai.
- `species_hint` chỉ là nhãn cũ để tham khảo, không phải nhãn mask đã xác minh.

## 1. Chốt quy tắc vẽ trước

Chỉ tạo một class tên **`shrimp_body`**, class ID **0**. Mục tiêu là tách và đếm
từng thân tôm; loại tôm vẫn do classifier riêng xử lý. Không tạo class tôm sú/thẻ
trong model này ở giai đoạn đầu.

Quy tắc thống nhất cho cả lô:

1. Mỗi con tôm có một polygon, ôm phần thân nhìn thấy từ phần đầu/ngực đến đuôi.
   Bao gồm giáp đầu ngực và quạt đuôi; không lấy râu, chân mảnh, càng dài, bóng đổ,
   bàn tay, thước, nước hay nền. Đi sát đường viền thân, không vẽ hình chữ nhật.
2. Tôm cong: đi theo đường viền cong thực tế; không bao cả vùng nền trong chỗ cong.
3. Hai con cạnh nhau: hai polygon riêng. Không gom cả đống tôm thành một polygon.
4. Khi che khuất: vẽ phần nhìn thấy, không đoán phần ẩn. Nếu không phân biệt được
   cá thể, đối tượng bị chia thành nhiều vùng khó vẽ bằng một polygon hoặc không
   xác định rõ thân, loại cả ảnh khỏi lô pilot (`include=no`, ghi lý do).
5. Ảnh nhiều con: phải gán nhãn tất cả cá thể thấy rõ. Không bỏ sót con ở mép ảnh.
6. Polygon phải có ít nhất ba điểm, không tự cắt, không có cạnh/điểm bị lặp thừa.
   Không cần thêm thật nhiều điểm trên cạnh thẳng.
7. Ảnh không có tôm chỉ được coi là negative sau khi đã kiểm tra. File label trống
   khác hoàn toàn với ảnh chưa được gán nhãn.

Định nghĩa này phù hợp bước tách thân/đếm. **Độ dài cạnh mask theo pixel chưa phải
chiều dài sinh học.** Đo cm cần thước chuẩn cùng mặt phẳng, xác định mốc giải phẫu,
kiểm soát tư thế và đánh giá sai số riêng ở phần tiếp theo.

## 2. Gán nhãn bằng CVAT

CVAT hỗ trợ polygon/mask và xuất `Ultralytics YOLO Segmentation`:
https://docs.cvat.ai/docs/dataset_management/formats/format-yolo-ultralytics/

1. Trong CVAT, tạo task ảnh, tạo duy nhất label `shrimp_body`.
2. Chọn các ảnh trong `segmentation/annotation_batch_001/images/` để tải lên.
   Chỉ chọn ảnh, không tải CSV vào task. Không đổi tên ảnh.
3. Dùng công cụ Polygon, áp dụng quy tắc ở trên. Làm thử 10 ảnh đầu và rà soát
   để thống nhất đường viền trước khi tiếp tục toàn bộ lô.
4. Xem lại từng ảnh để kiểm tra bỏ sót, gộp nhầm hoặc ăn vào nền.
5. Export annotations ở định dạng **Ultralytics YOLO Segmentation** (có thể có
   hậu tố phiên bản `1.0`). Không chọn YOLO Classification/Detection hoặc mask PNG.
6. Lưu ZIP xuất ra ở vị trí bạn chọn. Dùng lệnh dưới đây để nhập nhãn; thay đường
   dẫn ví dụ bằng đường dẫn file ZIP thực tế của bạn:

```powershell
cd D:\shrimpAI\backend\ai-engine
.\venv\Scripts\python.exe scripts/segmentation_data.py import-labels --batch segmentation/annotation_batch_001 --archive "D:\duong-dan\cvat-export.zip"
```

Lệnh chỉ đọc nhãn đúng tên ảnh, kiểm tra class map, không giải nén tùy ý hoặc ghi đè
nhãn đã có. Nếu phải sửa nhãn đã nhập, thay file `.txt` đó sau khi kiểm tra thủ công.
Không tự tạo nhãn trống cho các file bị thiếu trong ZIP.

Nhãn YOLO polygon là một dòng cho mỗi cá thể, các tọa độ chuẩn hóa theo kích thước
ảnh nằm trong `[0,1]`:

```text
0 x1 y1 x2 y2 x3 y3 ... xn yn
```

Nguồn định dạng: https://docs.ultralytics.com/datasets/segment/

## 3. Xác nhận nhãn và nhóm nguồn

Mở `annotation_manifest.csv` bằng trình soạn thảo hoặc ứng dụng bảng tính:

- `include=yes`: dùng ảnh; `include=no`: loại ảnh, ghi lý do vào `notes`.
- `reviewed=yes`: chỉ điền sau khi thực sự kiểm tra polygon và số cá thể.
- `confirmed_empty=no`: ảnh có tôm và có polygon.
- `confirmed_empty=yes`: đã xác nhận không có tôm, đi kèm file `.txt` trống.
- `group_id`: mọi ảnh cùng con tôm, cùng lượt chụp hoặc các frame cùng video phải
  dùng chung giá trị. Dữ liệu cũ chỉ có nhóm gần trùng, thiếu thông tin lượt chụp;
  hãy gom thêm nếu nhận ra cùng nguồn/mẫu. Không dùng tên loài làm group_id.
- `sha256`: không sửa. Nếu ảnh bị resize/rotate sau khi gán nhãn thì phải chuẩn bị
  và gán nhãn lại đúng phiên bản; không sửa hash để bỏ qua kiểm tra.

Không thay các ô `reviewed` bằng `yes` hàng loạt khi chưa rà soát. Không cần sửa
cột `species_hint` để quyết định mask: model này chỉ có một lớp thân tôm.

## 4. Đóng băng bộ segmentation

Sau khi hoàn tất nhãn và xác nhận:

```powershell
.\venv\Scripts\python.exe scripts/segmentation_data.py build --batch segmentation/annotation_batch_001 --output segmentation/datasets/v1
.\venv\Scripts\python.exe scripts/segmentation_data.py validate --data segmentation/datasets/v1
```

Build kiểm tra nhãn rồi chia khoảng 70/15/15 theo nhóm, có positive trong mỗi tập.
Tỷ lệ thực tế thay đổi theo kích thước nhóm. Cùng group hoặc ảnh gần giống không
nằm chéo các tập. Dataset có `data.yaml`, ảnh/nhãn, manifest hash và thống kê.
Output đã tồn tại sẽ không bị ghi đè. Sửa dữ liệu phải tạo phiên bản mới.
Kiểm tra tự động xác nhận định dạng và tính toàn vẹn, không thay thế kiểm tra chất
lượng nhãn. Hash không chứng minh các ảnh khác nhau không cùng một cá thể.

## 5. Train — chỉ sau khi có dataset hợp lệ

```powershell
.\venv\Scripts\python.exe scripts/segmentation_model.py train --data segmentation/datasets/v1 --output models/segmentation_v1 --epochs 50 --batch 4 --imgsz 640 --device cpu
```

Base mặc định: `yolov8n-seg.pt`, tải ở lần train đầu nếu chưa có. Máy hiện tại dùng
PyTorch CPU; train segmentation sẽ nặng hơn classification. Chỉ dùng `--device 0`
khi đã có NVIDIA GPU và PyTorch CUDA tương thích.

Checkpoint mới: `models/segmentation_v1/shrimp_segment_best.pt`. Model phân loại
`models/shrimp_model_best.pt` không bị thay thế. Một lớp COCO hay checkpoint
classification sẽ không được chấp nhận làm model tách thân tôm khi preview.

## 6. Đánh giá validation rồi mới test

```powershell
.\venv\Scripts\python.exe scripts/segmentation_model.py evaluate --data segmentation/datasets/v1 --checkpoint models/segmentation_v1/shrimp_segment_best.pt --split val --output models/segmentation_v1/validation_evaluation
```

Xem mask mAP50/mAP50-95, box mAP, sai số đếm trung bình (`mean_absolute_error`), tỷ lệ
đếm chính xác và các ảnh bị gộp/tách nhầm. Đếm dùng threshold cố định 0.5, có thể
điều chỉnh bằng `--count-conf` trên validation. Không chọn threshold trên test.
Sau khi chốt mô hình/cấu hình, chạy tương tự với `--split test` và output mới.
Mỗi output đánh giá được giữ riêng; không ghi đè hoặc dùng test để chọn model.

## 7. Xem mask trên một ảnh

```powershell
.\venv\Scripts\python.exe scripts/segmentation_model.py predict --checkpoint models/segmentation_v1/shrimp_segment_best.pt --image "D:\duong-dan\anh-tom.jpg" --output segmentation/previews/sample_001
```

Kết quả: `overlay.jpg` và `prediction.json`, gồm số cá thể dự đoán, polygon, diện
tích mask và trục lớn hình chiếu tính bằng pixel. Cm, gram và đồng đều vẫn là
`null` khi chưa hiệu chuẩn/kiểm chứng. Không tự bật phần này vào ứng dụng trước
khi mask và sai số đếm đạt yêu cầu sử dụng thực tế.

## Thu thập dữ liệu tiếp

Lô 90 ảnh chỉ giúp bắt đầu gán nhãn. Cần bổ sung ảnh từ camera thực tế: khay/nền
khác nhau, ánh sáng khác nhau, một/nhiều con, các cỡ tôm, chạm nhau và negative
không có tôm (khay, bàn tay, thước, vật dễ nhầm). Ghi lượt chụp/video ngay khi thu
thập để chia nhóm chính xác. Tách riêng bộ test thực tế trước khi điều chỉnh model.
Mọi negative cũng cần được con người xác nhận; không lấy một số ảnh không rõ nhãn
rồi mặc định là không có tôm.
