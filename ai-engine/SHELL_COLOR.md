# Màu vỏ quan sát trong ảnh — thử nghiệm

Luồng `/predict` chỉ phân tích màu khi presence gate xác nhận có tôm. Model tách
thân phải cho đúng một detection ở confidence >=0,8; vùng mask chiếm 2–85% ảnh,
có ít nhất 256 pixel tại vùng lõi cách xa biên mask. Loại pixel quá tối hoặc gần trắng bị phản sáng;
nếu dưới 50% vùng lấy mẫu còn dùng được thì trả chưa đánh giá. Không có fallback
lấy màu cả ảnh. Confidence cao không bảo đảm mask đúng; các điều kiện này chỉ là
bộ lọc kỹ thuật, chưa phải đánh giá chất lượng được hiệu chuẩn.

Phân nhóm màu bằng HSV, độc lập với tên giống; màu đại diện là median RGB của
nhóm phổ biến nhất. Kết quả là màu quan sát dưới ánh sáng hiện tại, không phải
phép đo sắc tố, độ trong suốt, độ tươi hoặc sức khỏe. Không cần train model màu
riêng cho bước mô tả này. Đếm, kích thước và bệnh lý vẫn chưa bật.

Checkpoint mask thử nghiệm được sao chép từ đợt eight_v5 vào
`models/shell_color_v1/body_mask.pt`; `metadata.json` ghi nguồn và SHA256.
Biến `SHRIMP_COLOR_MODEL_PATH` cho phép chọn checkpoint segment một lớp
`shrimp_body` khác. Thiếu/sai checkpoint chỉ làm màu chưa đánh giá, không làm
hỏng phân loại giống. File `.pt` đang được gitignore: khi triển khai cần chuyển
checkpoint riêng cùng metadata, hoặc đặt biến đường dẫn tới artifact đã tải.

Khởi động lại Python server (`python server.py`) và backend/frontend sau khi cập
nhật. Contract v3 giúp backend nhận ra Python server cũ và chuyển sang CLI hiện
tại. Kết quả màu được lưu trong JSON `colorAnalysis` đã có của lịch sử, không cần
migration database. Lịch sử cũ không được tính lại; giao diện không dùng nội dung
màu cũ nếu thiếu cờ `assessed`.

Đã kiểm tra màu thân không bị đổi bởi nền xanh, thiếu mask/ảnh quá tối/cháy sáng
không trả màu, phân loại giống vẫn hoạt động. Build backend/frontend đạt; mẫu ảnh
thật có thể vẫn chưa đánh giá do mask không đạt. Cần kiểm chứng mask và màu trên
nhiều điều kiện ánh sáng trước khi coi đây là tính năng chính thức.
