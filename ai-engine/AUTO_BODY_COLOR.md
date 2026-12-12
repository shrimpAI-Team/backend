# Tự khoanh vùng thân và lấy màu — nền đơn giản

Luồng áp dụng chung cho 8 nhóm, không suy màu từ tên giống:
presence gate → model mask → lấy màu lõi thân → polygon chuẩn hóa trả qua Nest
và hiển thị chồng trên đúng ảnh đã tải. Model nhiều mask bị từ chối. Nếu không
có mask model, thử tách nền bằng khoảng cách Lab khi viền ảnh gần đồng nhất,
chỉ một thành phần nổi bật, không chạm mép ảnh và hình đủ dài. Không dùng toàn
ảnh làm mask khi tách thất bại.

Phương pháp tách nền là heuristic, không phải mô hình nhận diện tôm mới; nó
không chứng minh vùng nổi bật là thân tôm. Chỉ chạy sau presence gate và được
ghi rõ `simple_background_experimental` trên giao diện. Tay, thước, bóng đổ,
nước gợn hoặc tôm chạm nhau có thể gây thất bại/nhầm. Nên chụp một con nằm
trọn ảnh trên nền đơn sắc mờ, không đặt trên tay/thước, ánh sáng đều.

Khi có polygon, giao diện hiển thị “Vùng thân tự động · Thử nghiệm”. Người dùng
có thể xem vùng xanh và dùng công cụ chọn tay riêng nếu sai. Mask có thể được
hiển thị dù lấy màu chưa đủ pixel; không biến mask thành kết luận kích thước,
số lượng, sức khỏe hay độ trong suốt. Polygon/method được lưu cùng JSON màu
trong lịch sử mới; lịch sử cũ không có polygon.

Contract v4 giúp backend phát hiện Python server cũ và dùng CLI hiện tại.
Khởi động lại backend/frontend; nếu có Python server riêng cần khởi động lại nó.

Đã kiểm tra nền trống, một vật dài trên nền đồng nhất, hai vật tách rời và nền
nhiễu; build backend/frontend và các kiểm tra liên quan đạt. Các kiểm tra tổng
hợp xác minh hành vi bộ lọc, không chứng minh độ chính xác trên tôm thật. Thử
8 ảnh có nhãn từ lô bổ sung trước (không phải test độc lập, đa số nền phức tạp)
chỉ 1 ảnh trả màu+polygon. Vì vậy đây là luồng thử nghiệm cho cả 8 nhóm, chưa
phải tính năng đã đạt chất lượng nhận diện cho cả 8 giống. Cần bộ ảnh nền đơn
giản thực tế được gán mask độc lập để định lượng trước khi công bố độ chính xác.
