# Dữ liệu cảnh báo dấu hiệu bất thường — bản nghiên cứu

## Nguồn

1. Sarder Iftekhar Ahmed, Dewan Md. Farid (2025), TigerShrimpBD v1,
   DOI https://doi.org/10.17632/9dj4sk5d55.1 .
2. Mohammad Manzurul Islam, Anabil Sarker, Ashiquzzaman Choudhury, Noortaz Ahmed,
   Ahmed Abdal Shafi Rasel Rasel (2025), ShrimpDiseaseImageBD v3,
   DOI https://doi.org/10.17632/jhrtdj9txm.3 .

Cả hai nguồn CC BY 4.0: https://creativecommons.org/licenses/by/4.0/ . Nhãn gốc
do tác giả cung cấp, chưa được dự án xác nhận bằng xét nghiệm. Các thay đổi của
dự án: chuẩn hóa tên lớp, chỉ chọn ảnh gốc để chia tập, loại bản sao/nhãn xung
đột, nhóm ảnh tương tự và chuỗi mã cá thể trước khi tạo split mới.

## Thư mục và tái tạo

- `disease_data/external/9dj4sk5d55`: toàn bộ Original và Augmented của TigerShrimpBD.
- `disease_data/external/jhrtdj9txm/Root`: ZIP ảnh gốc, ZIP ảnh có nhãn, tài liệu nguồn.
- `disease_data/external/download_manifest.json`: URL, phiên bản, kích thước và SHA256 nguồn.
- `disease_data/raw_bd`: giải nén ảnh gốc; bỏ qua file metadata `__MACOSX`/`._` khi chuẩn bị.
- `disease_data/curated_v1`: split mới, manifest hash, quarantine và attribution.
- `models/disease_published_v2`: checkpoint riêng và báo cáo; không ghi đè model giống/màu.

```powershell
.\venv\Scripts\python.exe scripts/download_disease_sources.py
.\venv\Scripts\python.exe scripts/prepare_disease_sources.py
.\venv\Scripts\python.exe scripts/train_published_disease.py --epochs 8
```

Downloader tiếp tục tải tệp chưa có/sai hash. Các output dataset/training yêu cầu
thư mục mới, không ghi đè kết quả. Ảnh, ZIP và checkpoint lớn bị gitignore; push
mã nguồn không tự cung cấp các artifact này cho người khác.

Ảnh Augmented và ảnh trong gói Annotated được lưu nhưng không nhân đôi vào tập
classification. Các chuỗi BD `*-img-*` được gom cùng nhóm; vẫn thiếu ID ao/cá
thể đầy đủ ở cả hai nguồn nên không thể chứng minh độc lập giữa toàn bộ lượt chụp.
Ảnh mẫu cho thấy bối cảnh/nền khác nhau giữa lớp; điểm test cùng nguồn có thể bị
ảnh hưởng bởi nền. Không dùng điểm đó như độ chính xác ngoài thực tế.

## Phạm vi và tên lớp

| Lớp nghiên cứu | Cách hiểu khi làm sản phẩm sau này |
|---|---|
| black_gill | Nghi có dấu hiệu mang sẫm/đen theo nhãn nguồn |
| white_spot_like | Hình ảnh tương tự nhóm nhãn đốm trắng, chưa xác nhận WSSV |
| yellow_head_like | Hình ảnh tương tự nhóm nhãn đầu vàng |
| black_gill_white_spot_like | Nhóm nhãn kết hợp của nguồn BD |
| no_visible_target_sign | Không thấy dấu hiệu mục tiêu theo nhãn nguồn, không khẳng định khỏe |

**Không có bằng chứng dữ liệu bệnh cho đủ 8 nhóm tôm của ứng dụng.** TigerShrimpBD
chỉ nêu tôm sú; BD không có nhãn giống theo từng ảnh trong cấu trúc phát hành.
Không tự gán giống từ model hiện tại để giả lập dữ liệu bệnh cho các giống thiếu.
`production_supported_species` của model nghiên cứu giữ rỗng; chưa bật cảnh báo
trong endpoint sản phẩm, chưa kết luận mắc bệnh hoặc khuyến nghị điều trị.

Muốn bật cảnh báo cần rà nhãn, test ngoài nguồn/ao, kiểm tra riêng từng giống có
dữ liệu và hiệu chuẩn ngưỡng từ chối. Các giống ngoài phạm vi tiếp tục “Chưa đánh
giá”. Đốm trắng bằng mắt không xác nhận được tác nhân WSSV; xem tài liệu WOAH:
https://www.woah.org/fileadmin/Home/eng/Health_standards/aahm/current/2.2.08_WSSV.pdf .

## Kết quả đã hoàn tất

Xem `models/disease_published_v2/RESULTS.md`, `report.json` và `heldout_detail.json`. Test 326 ảnh: top-1 78,53%, macro recall 73,00%, recall đen mang chỉ 21,62%. Chưa bật trong ứng dụng; chưa có dữ liệu kiểm chứng cho đủ 8 giống. Checkpoint và dataset đã tạo xong, không cần người dùng chạy lại đợt train này.
