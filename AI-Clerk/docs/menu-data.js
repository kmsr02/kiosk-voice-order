// Edit this catalog to change categories, prices, temperature choices, and detail tags.
// Each category can contain three to ten items. "없음" is for food without a temperature choice.
window.kioskCatalog = [
  {
    id: 'coffee', name: '커피', items: [
      { id: 'coffee-basic', name: '커피', price: 2500, temperatures: ['ICE', 'HOT'], tags: ['고소함'] },
      { id: 'americano', name: '아메리카노', price: 3000, temperatures: ['ICE', 'HOT'], tags: ['깔끔함'] },
      { id: 'cafe-latte', name: '카페라떼', price: 3800, temperatures: ['ICE', 'HOT'], tags: ['포근함', '고소함'] },
      { id: 'vanilla-latte', name: '바닐라라떼', price: 4300, temperatures: ['ICE', 'HOT'], tags: ['달콤함', '포근함'] },
      { id: 'cold-brew', name: '콜드브루', price: 3900, temperatures: ['ICE'], tags: ['깔끔함'] },
      { id: 'cafe-mocha', name: '카페모카', price: 4500, temperatures: ['ICE', 'HOT'], tags: ['초코', '달콤함'] },
    ],
  },
  {
    id: 'tea', name: '차', items: [
      { id: 'chamomile', name: '캐모마일', price: 3600, temperatures: ['HOT'], tags: ['포근함', '향긋함'] },
      { id: 'earl-grey', name: '얼그레이', price: 3600, temperatures: ['ICE', 'HOT'], tags: ['향긋함'] },
      { id: 'citron-tea', name: '유자차', price: 3900, temperatures: ['ICE', 'HOT'], tags: ['상큼함', '과일'] },
      { id: 'peach-iced-tea', name: '복숭아 아이스티', price: 3300, temperatures: ['ICE'], tags: ['과일', '달콤함'] },
      { id: 'green-tea', name: '녹차', price: 3500, temperatures: ['ICE', 'HOT'], tags: ['깔끔함', '향긋함'] },
      { id: 'peppermint-tea', name: '페퍼민트', price: 3600, temperatures: ['HOT'], tags: ['상쾌함', '향긋함'] },
      { id: 'rooibos-tea', name: '루이보스', price: 3700, temperatures: ['HOT'], tags: ['포근함', '향긋함'] },
      { id: 'hibiscus-tea', name: '히비스커스', price: 3800, temperatures: ['ICE', 'HOT'], tags: ['상큼함', '향긋함'] },
      { id: 'ginger-tea', name: '생강차', price: 3900, temperatures: ['HOT'], tags: ['포근함'] },
      { id: 'grapefruit-tea', name: '자몽차', price: 4200, temperatures: ['ICE', 'HOT'], tags: ['상큼함', '과일'] },
    ],
  },
  {
    id: 'ade', name: '에이드', items: [
      { id: 'lemon-ade', name: '레몬에이드', price: 4500, temperatures: ['ICE'], tags: ['상큼함', '과일'] },
      { id: 'grapefruit-ade', name: '자몽에이드', price: 4700, temperatures: ['ICE'], tags: ['상큼함', '과일'] },
      { id: 'green-grape-ade', name: '청포도에이드', price: 4700, temperatures: ['ICE'], tags: ['과일', '달콤함'] },
      { id: 'strawberry-ade', name: '딸기에이드', price: 4900, temperatures: ['ICE'], tags: ['과일', '상큼함'] },
    ],
  },
  {
    id: 'juice', name: '주스', items: [
      { id: 'orange-juice', name: '오렌지주스', price: 4500, temperatures: ['ICE'], tags: ['상큼함', '과일'] },
      { id: 'apple-juice', name: '사과주스', price: 4300, temperatures: ['ICE'], tags: ['과일', '달콤함'] },
      { id: 'kiwi-juice', name: '키위주스', price: 4800, temperatures: ['ICE'], tags: ['상큼함', '과일'] },
      { id: 'watermelon-juice', name: '수박주스', price: 5000, temperatures: ['ICE'], tags: ['과일', '시원함'] },
    ],
  },
  {
    id: 'smoothie', name: '스무디', items: [
      { id: 'strawberry-smoothie', name: '딸기스무디', price: 4900, temperatures: ['ICE'], tags: ['과일', '달콤함'] },
      { id: 'mango-smoothie', name: '망고스무디', price: 4900, temperatures: ['ICE'], tags: ['과일', '달콤함'] },
      { id: 'chocolate-smoothie', name: '초코스무디', price: 4800, temperatures: ['ICE'], tags: ['초코', '달콤함'] },
      { id: 'yogurt-smoothie', name: '요거트스무디', price: 4900, temperatures: ['ICE'], tags: ['상큼함', '부드러움'] },
    ],
  },
  {
    id: 'dessert', name: '디저트', items: [
      { id: 'chocolate-cookie', name: '초코쿠키', price: 2200, temperatures: ['없음'], tags: ['초코', '달콤함'] },
      { id: 'butter-scone', name: '버터스콘', price: 3200, temperatures: ['없음'], tags: ['고소함', '포근함'] },
      { id: 'cheese-cake', name: '치즈케이크', price: 5600, temperatures: ['없음'], tags: ['부드러움', '달콤함'] },
      { id: 'brownie', name: '브라우니', price: 4600, temperatures: ['없음'], tags: ['초코'] },
      { id: 'strawberry-cake', name: '딸기케이크', price: 5900, temperatures: ['없음'], tags: ['과일', '달콤함'] },
    ],
  },
  {
    id: 'bakery', name: '베이커리', items: [
      { id: 'croissant', name: '크루아상', price: 3500, temperatures: ['없음'], tags: ['고소함'] },
      { id: 'salt-bread', name: '소금빵', price: 3200, temperatures: ['없음'], tags: ['고소함', '포근함'] },
      { id: 'chocolate-muffin', name: '초코머핀', price: 3800, temperatures: ['없음'], tags: ['초코', '달콤함'] },
      { id: 'banana-bread', name: '바나나브레드', price: 3900, temperatures: ['없음'], tags: ['과일', '포근함'] },
    ],
  },
];
