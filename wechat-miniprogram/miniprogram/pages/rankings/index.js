const java = require('../../java-client');

const slots = [{id:'', label:'全天'}, {id:'lunch', label:'午餐'}, {id:'dinner', label:'晚餐'}];
const dayMs = 86400000;
const shanghaiNow = () => Date.now() + 8 * 3600000;
const todayInShanghai = () => new Date(shanghaiNow()).toISOString().slice(0, 10);
const midnight = date => Date.parse(date + 'T00:00:00Z');
const shiftDay = (date, step) => new Date(midnight(date) + step * dayMs).toISOString().slice(0, 10);

function rankingItems(result, date, slot) {
  if (result?.date !== date || (result.slot ?? '') !== slot || !Array.isArray(result.items) || result.items.length > 3)
    throw Error('榜单与查询条件不符');
  const seen = new Set();
  return result.items.map(({title, rank, portions}, i, rows) => {
    const previous = rows[i - 1];
    const expected = i ? previous.rank + Number(portions !== previous.portions) : 1;
    if (typeof title !== 'string' || !title.trim() || seen.has(title) ||
        !Number.isSafeInteger(portions) || portions <= 0 || rank !== expected ||
        (i && portions > previous.portions)) throw Error('榜单数据异常');
    seen.add(title);
    return {title, rank, portions, tied:previous?.rank === rank || rows[i + 1]?.rank === rank,
      width:Math.round(portions / rows[0].portions * 100)};
  });
}

Page({
  data: {slots, slot:'', date:'', today:'', items:[], busy:true, restricted:false, error:''},
  onShow() {
    this.beginVisit();
    return this.reload();
  },
  beginVisit() {
    this.endVisit();
    this.visit = {session:java.sessionVersion()};
    this.watchMidnight();
  },
  watchMidnight() {
    const visit = this.visit;
    // 固定查看历史日期时只更新日历标签，正在看“今天”才切到新一天。
    visit.timer = setTimeout(() => {
      if (this.visit !== visit) return;
      this.watchMidnight();
      const today = todayInShanghai();
      if (today === this.data.today) return;
      if (this.data.date === this.data.today) return this.reload();
      this.setData({today, dayName:this.data.date === shiftDay(today, -1) ? '昨天' : ''});
    }, dayMs - shanghaiNow() % dayMs);
  },
  endVisit() {
    if (this.visit) clearTimeout(this.visit.timer);
    this.visit = null;
  },
  onHide() {
    this.endVisit();
    this.setData({items:[], busy:false, error:'', restricted:false});
  },
  onUnload() { this.endVisit(); },
  onPullDownRefresh() { return this.reload().finally(() => wx.stopPullDownRefresh()); },
  selectedDate() {
    return this.data.date === this.data.today ? todayInShanghai() : this.data.date;
  },
  reload() { return this.load(this.selectedDate(), this.data.slot); },
  stepDay(event) {
    const step = Number(event.currentTarget.dataset.step);
    if (this.data.date && (step === -1 || step === 1)) return this.load(shiftDay(this.selectedDate(), step), this.data.slot);
  },
  goToday() { return this.load(todayInShanghai(), this.data.slot); },
  selectDate(event) {
    const date = event.detail.value;
    if (date !== this.data.date) return this.load(date, this.data.slot);
  },
  selectSlot(event) {
    const slot = event.currentTarget.dataset.slot;
    if (slot !== this.data.slot && slots.some(s => s.id === slot)) return this.load(this.selectedDate(), slot);
  },
  async load(date, slot) {
    if (!this.visit) return;
    if (this.visit.session !== java.sessionVersion()) this.beginVisit();
    const visit = this.visit;
    const today = todayInShanghai();
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || date < '0001-01-01' || date > today ||
        !Number.isFinite(midnight(date)) || shiftDay(date, 0) !== date) return;
    const ticket = visit.ticket = {};
    const dayName = date === today ? '今天' : date === shiftDay(today, -1) ? '昨天' : '';
    const weekday = '周' + '日一二三四五六'[new Date(midnight(date)).getUTCDay()];
    this.setData({date, today, dayName, weekday, slot, busy:true, items:[], restricted:false, error:''});
    try {
      const result = await java.mealRankings(date, slot);
      if (this.visit !== visit || ticket !== visit.ticket || visit.session !== java.sessionVersion()) return;
      this.setData({items:rankingItems(result, date, slot)});
    } catch (err) {
      if (this.visit !== visit) return;
      // 即使查询日期已经变了，较早请求返回的撤权结果仍然适用于当前会话。
      if (err.status === 401 || err.code === 'SESSION' || visit.session !== java.sessionVersion()) {
        visit.ticket = null;
        this.setData({items:[], busy:false, error:'登录状态已变化，请重新登录。'});
      } else if (err.status === 403 || ['MEMBER_REVOKED','MEMBER_PENDING'].includes(err.code)) {
        visit.ticket = null;
        this.setData({items:[], restricted:true, busy:false, error:''});
      } else if (ticket === visit.ticket) {
        this.setData({error:'暂时无法读取销量榜，请稍后重试。'});
      }
    } finally {
      if (this.visit === visit && ticket === visit.ticket) this.setData({busy:false});
    }
  }
});
