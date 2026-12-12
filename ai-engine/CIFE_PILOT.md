# Thử nghiệm phân loại CIFE v5

Đã kiểm tra ZIP người dùng tải và huấn luyện một bộ phân loại nhị phân thử nghiệm.
**Chưa tích hợp vào API/UI cảnh báo bệnh** vì khả năng nhận ra nhãn nhiễm còn thấp,
đặc biệt khi chuyển nguồn ảnh. Không có kết quả xác thực cho cả 8 nhóm tôm.

## Nguồn và kiểm tra nhãn

- Nguồn: [Precision Aquatics CIFE — Black Gill Disease v5](https://universe.roboflow.com/precision-aquatics-cife/black-gill-disease/dataset/5).
- Tệp: `disease_data/external/cife/Black Gill Disease.v5i.folder.zip`.
- SHA256: `7f01effeee95282833fd1ea16fff60577462b3eebd2c84d74b10ce9ebc370ac2`.
- README trong ZIP công bố **CC BY 4.0**, do người dùng Roboflow cung cấp;
  giữ nguyên README và ảnh gốc ở `disease_data/external/cife/raw_v5`.
- 862 ảnh đọc được: 298 `Infected-Shrimp`, 562 `normal shrimp`, 2 `Unlabeled`.
  Loại 2 ảnh chưa nhãn, không tự gán nhãn bằng model.
- Đây là **nhãn toàn ảnh**, không có box/mask vùng mang. Tên nội bộ dùng
  `infected_source` và `normal_source` để tránh gọi nhãn nguồn là chẩn đoán đã xác nhận.
- Đã kiểm tra cấu trúc, khả năng đọc và fingerprint của toàn bộ ảnh; xem các bảng
  ảnh mẫu theo ngày và nhãn. Chưa có chuyên gia xác nhận lại từng nhãn, mã cá thể,
  loài hoặc xét nghiệm. Một số ảnh nhãn nhiễm không cho thấy mang rõ; không có cơ
  sở để tự sửa nhãn của tác giả. Nhiều ảnh là các góc chụp liên tiếp rất giống nhau.

## Chia dữ liệu để giảm rò rỉ

Tập chia gốc có **60 nhóm gần trùng nằm ở nhiều split**, gồm 1.134 cặp gần trùng
khác split theo bộ lọc pHash/dHash. Không dùng tập chia đó để tuyên bố chất lượng.

Chia lại theo ngày suy ra từ tên tệp, cố định trước khi huấn luyện:

| Tập | Ngày năm 2024 | Nhãn infected | Nhãn normal | Tổng |
|---|---|---:|---:|---:|
| Train | 13/06, 14/06, 03/07 | 176 | 378 | 554 |
| Validation | 15/06 | 79 | 54 | 133 |
| Test | 25/06 | 43 | 130 | 173 |

Không thấy trùng/gần trùng giữa các tập mới theo bộ lọc hiện tại hoặc với
`disease_data/curated_v1`. Điều này không chứng minh các cá thể/ao nuôi độc lập:
ngày trong tên tệp không phải mã cá thể; một con có thể được chụp ở nhiều ngày.
Manifest, hash và bảng ảnh mẫu: `disease_data/cife_day_v1`.

## Cách train

Giữ cố định CNN đặc trưng của `models/disease_published_v2/visual_signs_best.pt`;
train **đầu phân loại nhị phân mới**, không fine-tune lại toàn bộ CNN. Bảo toàn
toàn ảnh bằng EXIF RGB + letterbox 224 px, cân bằng trọng số theo lớp và nhóm chụp
10 phút suy ra từ tên tệp. Chọn L2 trong 0.01/0.1/1 bằng macro recall trên validation.
Lựa chọn được lưu trước khi chạy test; không chỉnh ngưỡng theo test.

Artefact: `models/cife_binary_v1/binary_head.npz`. Cần cả CNN đặc trưng, layer,
chuẩn hóa và thứ tự lớp trong `report.json`; không phải checkpoint YOLO độc lập.

## Kết quả

Validation macro recall: **91,3%**, nhưng test ngày khác thấp hơn rõ rệt:

| Kiểm tra | Khớp nhãn | Recall infected | Recall normal | Macro recall |
|---|---:|---:|---:|---:|
| CIFE test, 173 ảnh | 77,5% (134/173) | 34,9% (15/43) | 91,5% (119/130) | 63,2% |
| Model cũ quy đổi nhị phân, cùng test | 68,2% | 44,2% (19/43) | 76,2% (99/130) | 60,2% |
| Hồi quy khác nguồn, 195 ảnh test cũ | 60,5% | 9,9% (7/71) | 89,5% (111/124) | 49,7% |

Model mới bỏ sót **28/43** ảnh nguồn ghi infected và cảnh báo **11/130** ảnh nguồn
ghi normal. Accuracy tăng so với model cũ chủ yếu do ít cảnh báo ảnh normal hơn;
khả năng nhận ra infected giảm. Chỉ dự đoán toàn bộ test là normal cũng khớp
75,1%, nên không được dùng riêng con số 77,5% để kết luận tốt.

Đối chiếu model cũ quy đổi black_gill/combined thành infected, lớp khác thành normal;
đây chỉ là so sánh thăm dò vì hai hệ nhãn khác nhau. Hồi quy khác nguồn dùng dữ
liệu cũ đã xem trước, giữ BG/combined làm dương và no_visible_target_sign làm âm,
loại WSSV-only/yellow-head. Không dùng hồi quy này để chọn model. Các tỷ lệ là
độ khớp **nhãn nguồn**, không phải độ chính xác chẩn đoán lâm sàng.

## Bước tiếp theo

Chưa dùng model này làm cảnh báo bệnh cho người dùng. Cần người có chuyên môn
kiểm tra nhãn trên ảnh gốc, ưu tiên ảnh nhìn rõ vùng mang và phân biệt mang sẫm
với nội tạng/nền tối. Bổ sung mã cá thể/ao/lượt chụp, nhãn loài và đối chứng dễ
nhầm, rồi gán vùng mang để thử mô hình trên vùng liên quan. Giữ riêng tập từ
nguồn/cá thể mới trước khi điều chỉnh tiếp. Thêm epoch hoặc tự nhân bản ảnh hiện
tại không giải quyết việc thiếu bằng chứng nhãn và thiếu đa dạng cá thể.

## Tái lập và kiểm tra

Chạy tại `D:\shrimpAI\backend\ai-engine`:

```powershell
python scripts/prepare_cife.py
python scripts/train_cife_pilot.py
python scripts/evaluate_cife_regression.py
python -m unittest discover -s scripts -p test_cife_split.py
```

Các script cố ý dừng nếu phiên bản đầu ra đã tồn tại để không ghi đè kết quả/split;
muốn thử cấu hình mới phải tạo phiên bản mới. Báo cáo máy đọc được:
`models/cife_binary_v1/report.json`, `selection.json`, `cross_source_regression.json`.
