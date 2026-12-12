# Rà dữ liệu đen mang và train lại

## Kiểm tra dữ liệu

Đã xem contact sheet của 163 ảnh train có nhãn đen mang và 16 ảnh bị dự đoán sai
trong test cũ. Ảnh đối chiếu ở `disease_data/black_gill_review`. Phần lớn là ảnh
toàn con; mang nhỏ hoặc không nhìn rõ. Nhiều ảnh cùng cá thể/góc gần nhau có nền
xanh hoặc trắng. Không có căn cứ xét nghiệm/chuyên gia mới để tự đổi nhãn nguồn;
việc rà ảnh này không phải xác nhận bệnh hoặc chứng minh nhãn đều đúng.

Các chuỗi BD/ảnh gần trùng vẫn ở cùng nhóm split như đợt trước. Test cũ đã xem
được dùng để chẩn đoán lỗi và đối chiếu hồi quy, không còn là benchmark độc lập
cho cải tiến có mục tiêu lần này. Không chọn regularization/ngưỡng bằng test.

## Bổ sung và cách train

- Tạo 489 biến thể từ 163 ảnh TRAIN đen mang: lật ngang, sáng hơn 12%, tối hơn 12%.
- Không phải 489 ảnh chụp độc lập mới, không thêm ảnh val/test vào train.
- Ảnh và manifest: `disease_data/black_gill_augmented_train`.
- Dùng letterbox 224 với nền xám để giữ cả đầu/thân thay vì cắt giữa ảnh.
- Dùng CNN đã train làm bộ trích đặc trưng cố định, train lại đầu phân loại
  softmax 5 lớp với trọng số cân bằng lớp, nguồn và nhóm chụp. Biến thể cùng
  nhóm không được tăng tổng trọng số của nhóm một cách giả tạo.
- Chọn L2 theo macro recall trên validation trong ba cấu hình định trước.
- Artifact `models/disease_balanced_v3/balanced_head.npz` cần đi cùng checkpoint
  trích đặc trưng có hash trong `report.json`; không phải một file YOLO `.pt` mới.

Lệnh tái tạo: `python scripts/improve_black_gill.py`. Script từ chối ghi đè run
đã tồn tại. Không tự kích hoạt model vào endpoint ứng dụng. Vẫn thiếu dữ liệu
bệnh được kiểm chứng cho 8 nhóm tôm và thiếu test ngoài nguồn/cá thể độc lập.

Nguồn ảnh và nhãn: TigerShrimpBD, Ahmed & Farid (2025),
https://doi.org/10.17632/9dj4sk5d55.1 ; ShrimpDiseaseImageBD, Islam và cộng sự
(2025), https://doi.org/10.17632/jhrtdj9txm.3 ; CC BY 4.0. Các biến thể train
là thay đổi của dự án, không thể hiện sự xác nhận của tác giả nguồn.

## Kết quả đã hoàn tất

Xem `models/disease_balanced_v3/RESULTS.md`: recall đen mang trên test cũ tăng 21,6% → 45,9%, nhưng precision giảm 50,0% → 45,9%, accuracy tổng 78,5% → 77,0%. Giữ research-only; không tự bật cảnh báo.
