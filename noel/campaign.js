/* ==========================================================================
   CẤU HÌNH CHƯƠNG TRÌNH ĐẠI TIỆC GIÁNG SINH HAVANA (Thư mục riêng: noel/)
   - Muốn TẮT chương trình sau ngày 20.12: đổi enabled: true -> enabled: false
   - Ảnh popup đặt ngay trong thư mục noel/ (nhận cả popup-noel.jpeg & popup-noel.jpg)
   ========================================================================== */
window.HAVANA_NOEL_CAMPAIGN = {
  enabled: true,
  id: 'noel_2026_17_20',
  title: 'Đại Tiệc Giáng Sinh',
  dateRange: '17.12 – 20.12',
  popupImages: [
    'noel/popup-noel.jpeg',
    'noel/popup-noel.jpg'
  ],
  shippingFee: 16000,
  tiers: {
    1: 30,   // Mua 1 sản phẩm quần áo -> Giảm 30% 1 đôi giày dép bất kì
    2: 60,   // Mua 2 sản phẩm quần áo -> Giảm 60% 1 đôi giày dép bất kì
    3: 100   // Mua từ 3 sản phẩm quần áo -> TẶNG 0Đ (100%) 1 đôi giày dép bất kì
  }
};
