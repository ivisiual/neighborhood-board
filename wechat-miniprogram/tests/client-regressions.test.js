const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const app = path.resolve(__dirname, '../miniprogram');
const java = require(path.join(app, 'java-client.js'));

function openPage(name, params) {
  let definition;
  global.Page = value => { definition = value; };
  require(path.join(app, 'pages', name, 'index.js'));
  const page = {
    ...definition,
    data: structuredClone(definition.data),
    setData(patch) { Object.assign(this.data, patch); }
  };
  page.onLoad(params);
  return page;
}

global.wx = {
  getDeviceInfo: () => ({ platform: 'devtools' }),
  navigateTo() {},
  showToast() {}
};

test('真实回复迟到时，不得写进演示对话', async t => {
  let returnReply;
  t.mock.method(java, 'sendMessage', body => new Promise(resolve => {
    returnReply = () => resolve({
      conversationId: 'real-thread',
      messageId: body.messageId,
      kind: 'text',
      text: '真实会话的测试回复',
      citations: []
    });
  }));

  t.mock.method(java, 'getMe', async () => ({ status: 'approved', allowedActions: ['chat.send'] }));
  const page = openPage('chat', {});
  await page.onShow();
  const pending = page.send('今晚有什么饭');
  page.switchMode({ currentTarget: { dataset: { mode: 'demo' } } });
  returnReply();
  await pending;

  // 允许切换后丢弃旧回复，也允许在等待回复时暂缓切换。
  const reply = page.data.turns.find(turn => turn.text === '真实会话的测试回复');
  assert.ok(!reply || (page.data.mode === 'real' && !reply.demo),
    '真实会话的回复出现在演示模式或带有演示标记');
});

test('同名真实餐帖缺少报价标识时，不得向开发种子的报价提交草稿', async t => {
  const submissions = [];
  t.mock.method(java, 'createDraft', async body => {
    submissions.push(body);
    throw new Error('记录请求后停止');
  });

  const page = openPage('detail', { id: 'a-different-resident-post' });
  page.setData({ post: { id: 'a-different-resident-post', category: 'meal', title: '番茄牛腩饭' } });
  await page.bookManual();

  assert.ok(!submissions.some(body => body.offerId === '00000000-0000-4000-8000-000000000301'),
    '另一个同名帖的手动预订使用了开发种子的 offerId');
});
