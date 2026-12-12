# Cải thiện mask phục vụ màu vỏ

## Dữ liệu và giới hạn

Nguồn: dataset `eight_groups_v5`, nhãn thân assistant-reviewed của cả 8 nhóm,
negative đã sàng lọc và dữ liệu pilot. Các polygon đã được xem lại trong đợt
chuẩn bị trước; vẫn là nhãn xấp xỉ, chưa được chuyên gia xác nhận.

Dataset mới `color_masks_v2`: 145 file, gồm 108 train, 18 validation, 19 test.
Trong train, 17 ảnh mới của 8 nhóm được lặp 4 lần để tăng tần suất lấy mẫu;
các bản lặp giữ cùng split/capture group và cùng nội dung. Không tính 68 file
này là 68 ảnh độc lập. Validation có 8 ảnh dương (một ảnh mỗi nhóm) và 10 negative;
test có 9 ảnh dương và 10 negative. Không chọn ngưỡng bằng test.

Tái tạo dataset bằng `scripts/prepare_color_masks.py --source
segmentation/datasets/eight_groups_v5 --output <thư-mục-mới>`.

## Đánh giá phục vụ màu

`scripts/validate_shell_color.py` so sánh các ngưỡng trên validation, lưu ảnh mask
và số liệu từng ảnh. Điều kiện trả màu của ứng dụng vẫn gồm đúng một detection,
vùng thân chiếm 2–85% ảnh và đủ pixel sau lọc ánh sáng.

Tiêu chí kiểm tra vùng lấy mẫu: ít nhất 90% pixel lõi nằm trong polygon thân tham
chiếu, đồng thời phủ ít nhất 10% thân. IoU toàn thân vẫn được báo cáo riêng. Đây
là tiêu chí thử nghiệm phục vụ màu, không chứng nhận khả năng tách đầy đủ cá thể,
đo chiều dài hay độ chính xác màu tuyệt đối. Mẫu validation rất nhỏ không chứng
minh hoạt động tốt trong thực tế cho cả 8 nhóm.

Đã kiểm tra baseline ở 512 và 640: tại ngưỡng 0,8 có trường hợp trả màu nhưng
mask chưa bám thân tốt. Vì vậy không hạ ngưỡng đơn thuần hoặc khẳng định confidence
cao là mask đúng. Các checkpoint mới phải được so sánh bằng cùng cấu hình đánh giá.

## Cấu hình sử dụng

`scripts/shell_color.py` hỗ trợ `profile.json` cạnh checkpoint: `threshold`,
`imgsz`, `checkpoint_sha256`. Hash không khớp hoặc cấu hình sai sẽ trả màu chưa
đánh giá, không làm lỗi phân loại giống. Thiếu profile giữ cấu hình cũ 640/0,8.
Kiểm tra `scripts/test_shell_color.py` gồm nền không ảnh hưởng màu thân, ảnh
thiếu sáng/phản sáng, mask rỗng/nhiều mask, cấu hình và checkpoint không khớp.

## Kết quả đợt thực hiện

Đã hoàn tất hai đợt train: `shell_color_v2_training` 15 epoch (kế thừa, freeze
10), `shell_color_v3_training` 20 epoch (model nền, freeze 0). Đã đánh giá best/last
của v3 và best của v2 trên validation. Không checkpoint nào đạt tiêu chí chọn:
ít nhất hai ảnh được lấy vùng thân đúng và không có ảnh được chấp nhận sai ở cùng
ngưỡng. `models/shell_color_v2_training/selection.json` ghi `not_qualified`.
Không thay checkpoint `models/shell_color_v1/body_mask.pt`, không hạ ngưỡng phục vụ.
Test được giữ chưa dùng trong đợt này vì ứng viên chưa đạt validation.

Đã thêm `sampling_core`: chỉ lấy pixel có khoảng cách tới biên mask >= một nửa
khoảng cách lớn nhất (và >=2px), thay co biên cố định 3px. Bước này giảm ảnh hưởng
biên, nhưng làm giảm số pixel và có thể khiến ảnh tối/tôm nhỏ bị từ chối nhiều hơn.
Vùng lõi không đại diện toàn bộ hoa văn vỏ. Kiểm tra lại với checkpoint đang dùng
ở 640/0,8 vẫn có trường hợp mẫu còn lẫn nền; chưa thể xác nhận tính năng ổn định
cho cả 8 nhóm. Bộ lọc confidence không thể thay thế một model mask tốt.

10 kiểm tra mã (4 shell colour, 1 selection, 5 classification) đạt. Không thay
đổi schema/database hoặc giao diện trong đợt này. Cấu hình profile mới được kiểm
tra bằng hash; chưa tạo profile phục vụ từ ứng viên chưa đạt.

Các model chỉ mô tả màu nhìn thấy trong ảnh; không suy ra độ trong suốt, tươi,
bệnh lý, kích thước hoặc số con thương phẩm. Công việc còn lại là bổ sung nhãn
thân chất lượng ở mỗi nhóm, đặc biệt ảnh một con rõ thân và nhiều bối cảnh, trước
khi đánh giá bằng tập độc lập đủ lớn; chỉ chạy lại cùng bộ nhãn nhỏ chưa giải quyết
được vấn đề tổng quát hóa.
