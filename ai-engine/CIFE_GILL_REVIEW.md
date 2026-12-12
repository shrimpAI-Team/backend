# Rà nhãn, gán vùng mang và thử nghiệm CIFE

Đã hoàn thành **một đợt chọn ảnh và gán vùng quan sát**, chưa hoàn thành xác nhận
nhãn bệnh hoặc mô hình cảnh báo bệnh đủ tốt để tích hợp vào sản phẩm.

## Phạm vi đã rà

Từ 860 ảnh có nhãn CIFE, chọn đại diện theo ngày, nhãn nguồn và nhóm ảnh gần trùng,
không chọn theo việc model dự đoán đúng hay sai. Đã xem **102 ảnh**, gồm 78 ảnh
đại diện ban đầu và 24 ảnh train bổ sung. Đã loại **48 ảnh** khỏi đợt ROI vì nhiều
con ở tiền cảnh, góc lưng/chính diện/xiên khó xác định mang, mờ, ám màu mạnh hoặc
cắt mất vùng cần quan sát. **758 ảnh còn lại chưa được rà bằng mắt**, không nhập
vào bộ train ROI. Hai ảnh Unlabeled đã bị loại ở bước audit trước đó.

Giữ **54 ảnh có vùng nắp mang bên đầu-ngực đủ quan sát để đặt khung gần đúng**:

| Tập theo ngày đã khóa | Nhãn nguồn infected | Nhãn nguồn normal | Tổng |
|---|---:|---:|---:|
| Train: 13–14/06/2024 | 14 | 18 | 32 |
| Validation: 15/06/2024 | 10 | 2 | 12 |
| Test cũ: 25/06/2024 | 6 | 4 | 10 |

**Không đổi nhãn bệnh của ảnh nào.** Không thể xác định đúng/sai lâm sàng của
nhãn nguồn chỉ bằng ảnh hiện có. Dấu hiệu sẫm màu xuất hiện ở cả hai nhóm. Một
chuỗi ngày 25/06 có ảnh rất giống nhau với nhãn ngược nhau: C0184 (infected,
19:04:46) và C0369 (normal, 19:05:28). Đánh dấu nghi vấn, chưa khẳng định cùng cá
thể hoặc nhãn nào sai. Cần mã cá thể và người có chuyên môn xác minh. Không dùng
model để tự sửa nhãn, không loại đối chứng chỉ vì trông giống ảnh dương tính.

## Nhãn vùng đã tạo

Đầu ra chính: `disease_data/cife_gill_roi_v2`.

- `manifest.json`: ảnh nguồn, hash, split, nhãn nguồn, bbox chuẩn hóa và người gán.
- `images`, `labels`, `dataset.yaml`: ảnh và box YOLO một lớp vùng quan sát.
- `crops`: ảnh cắt vùng; `overlays`: ảnh có khung xanh để kiểm tra.
- `annotations_00.jpg` đến `annotations_04.jpg`: toàn bộ 54 ảnh đã gán khung.
- `excluded_reviewed.json`: 48 ảnh đã xem và lý do không dùng.
- `review_report.json`, `ATTRIBUTION.md`: phạm vi, giới hạn và trích nguồn.

Loại nhãn là **assistant approximate gill-cover ROI box**: khung vùng nắp mang
của con tôm nhìn rõ nhất, không phải mask mô mang, mask tổn thương, box tác nhân
bệnh hoặc nhãn đã được chuyên gia giải phẫu xác nhận. Đã xem lại toàn bộ bảng
overlay và siết các khung bị bao xuống chân ở v1; v1 được giữ làm bản nháp đã
thay thế, không dùng để train. Nguồn DFO mô tả dấu hiệu mang có thể thấy qua bên
vỏ nhưng cần phân biệt quan sát đại thể với xác nhận tổn thương:
https://www.dfo-mpo.gc.ca/science/aah-saa/diseases-maladies/blgillsp-eng.html

Ảnh CIFE do Precision Aquatics CIFE cung cấp, giấy phép CC BY 4.0 theo README
trong ZIP. Giữ nguyên ảnh và README gốc; ghi rõ việc chọn tập con, thêm box,
resize, cắt vùng trong attribution. Không có nhãn loài xác thực cho cả 8 nhóm.

## Train tìm vùng mang

Đã train YOLOv8n detector một lớp vùng nắp mang, ảnh 384 px, CPU, AdamW, chỉ dùng
32 ảnh train. Chọn best checkpoint bằng validation, không chọn theo test.

- v1: 20 epoch, giữ riêng làm thử nghiệm ngắn.
- v2: giới hạn 80 epoch, early stop ở 50; best ở epoch 30 theo validation.
- Checkpoint v2: `models/cife_gill_locator_v2/gill_cover_roi_best.pt`.
- SHA256: `53dd78c7e609de02c4706ef90f170322dd7f8af774dd173650b0f5ac446862ea`.

Ở ngưỡng confidence **0,25** đã định trước, **0/10 ảnh test cũ** có vùng được
chấp nhận. Chẩn đoán riêng các đề xuất điểm thấp tại 0,001 cho thấy 6/10 ảnh có
đề xuất khớp khung tham chiếu IoU >= 0,5; điểm chỉ khoảng 0,003–0,221. Đây là
**đề xuất yếu**, không tính là kết quả tự khoanh đủ tin cậy. Không hạ ngưỡng vận
hành để ép kết quả xuất hiện. Các khung tham chiếu cũng chỉ là nháp do assistant
gán, nên IoU không phải độ chính xác giải phẫu được chuyên gia xác nhận.

Xem `models/cife_gill_locator_v2/report.json`, `training/results.csv` và
`low_score_diagnostics/test_00.jpg`, `test_01.jpg`. Khung xanh là vùng tham chiếu;
khung cam là đề xuất điểm thấp, không phải phát hiện được chấp nhận.

## Train phân loại trên vùng cắt

Đã thử hai đầu phân loại mới trên cùng tập 32/12/10 ảnh, cùng CNN đặc trưng giữ
cố định và quy tắc chọn L2 từ validation: toàn ảnh đối chiếu với ảnh cắt thủ công.

| Cách dùng ảnh | Khớp nhãn test cũ | Nhận ra nhãn infected | Nhận ra nhãn normal |
|---|---:|---:|---:|
| Toàn ảnh | 6/10 | 2/6 | 4/4 |
| Vùng cắt thủ công | 4/10 | 0/6 | 4/4 |

Vùng cắt chưa cải thiện phân loại bệnh; model crop dự đoán cả 10 ảnh là normal.
Validation chỉ có 2 ảnh normal, nhiều khung cùng chuỗi chụp nên kết quả rất kém
ổn định. Test đã xem trước ở các đợt trước, chỉ là hồi quy thăm dò, không phải
benchmark độc lập. Nhãn nguồn chưa xác nhận nên không gọi các tỷ lệ này là độ
chính xác chẩn đoán. Model tại `models/cife_gill_crop_v1` giữ riêng, **chưa đưa
vào API/UI**, không ghép detector và crop thành pipeline bệnh hoạt động.

## Phần còn thiếu để làm tiếp có cơ sở

1. Chuyên gia kiểm tra khung nắp mang và xác nhận nhãn tổn thương/ca bệnh, ưu tiên
   các ảnh đối chứng sẫm màu và chuỗi nhãn trái ngược. Cần bằng chứng gắn đúng
   cá thể; ảnh đẹp không tự làm nhãn bệnh trở nên đáng tin.
2. Bổ sung ảnh cận mang có mã cá thể, loài và nhiều lượt chụp/ao khác nhau, cùng
   các ảnh âm tính dễ nhầm và ảnh không thấy mang. Nhiều frame cùng một con không
   được tính như nhiều ca bệnh độc lập.
3. Sau khi có nhãn đáng tin, mở rộng vùng gán, chia theo cá thể/ao và giữ tập nguồn
   mới chưa dùng để điều chỉnh. Chỉ khi vượt kiểm tra đó mới bật cảnh báo biểu
   hiện bất thường; chưa có cơ sở bật chẩn đoán cho cả 8 giống.

## Tái lập

Chạy tại `D:\shrimpAI\backend\ai-engine`:

```powershell
python scripts/prepare_cife_gill_roi.py
python scripts/test_cife_gill_roi.py
python scripts/train_cife_gill_locator.py --allow-assistant-roi --version cife_gill_locator_v2 --epochs 80
python scripts/train_cife_gill_crop.py
python scripts/inspect_cife_gill_locator.py
```

Các đầu ra đã tồn tại được bảo vệ khỏi ghi đè. Muốn thử lại phải dùng phiên bản
đầu ra mới. Danh sách candidate gốc nằm ở `disease_data/cife_gill_review_v1`;
giữ thư mục này để tái lập việc chọn ảnh. Kiểm tra tự động đã chạy gồm phép đổi
tọa độ pad, IoU, hash ảnh, box khớp manifest, ngày chụp và ảnh gần trùng không
nằm khác split. Chúng kiểm tra tính nhất quán dữ liệu, không xác nhận bệnh học.
