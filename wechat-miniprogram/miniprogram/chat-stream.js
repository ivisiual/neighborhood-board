// 按 LF 拆字节，整行再解码。UTF-8 多字节字符中不会出现 0x0a。
// 部分微信运行环境没有 TextDecoder，也不能依赖 Node 的 Buffer。
function decode(bytes) {
  if (typeof TextDecoder === 'function') return new TextDecoder('utf-8', {fatal:true}).decode(Uint8Array.from(bytes));
  let escaped = '';
  for (const byte of bytes) escaped += '%' + byte.toString(16).padStart(2, '0');
  return decodeURIComponent(escaped);
}

function supported() {
  if (typeof wx === 'undefined' || !wx.request || !wx.canIUse) return false;
  try {
    return wx.canIUse('request.object.enableChunked') || wx.canIUse('request.return.onChunkReceived');
  } catch (_) { return false; }
}

const interrupted = () => Object.assign(new Error('回复中断，请重试原问题。'), {code:'CHAT_STREAM'});

function receive({url, header, data, stream, describe, check}) {
  return new Promise((resolve, reject) => {
    let task, settled = false, started = false, reply, size = 0;
    let pending = [], invalid = false;

    function stop(error) {
      if (settled) return;
      settled = true;
      reject(error);
      if (task && task.abort) task.abort();
    }
    stream.abort = () => stop(interrupted());
    if (stream.cancelled) return stream.abort();

    function line(text) {
      if (!text.trim() || settled || reply) return;
      const event = JSON.parse(text);
      if (!event || !['start','status','delta','error','done'].includes(event.type)) throw interrupted();
      started = true;
      check();
      if (event.type === 'error') {
        const message = typeof event.message === 'string' && event.message || '小帮手暂时无法回复，请重试。';
        stop(Object.assign(new Error(message), {code:event.code}));
      } else if (event.type === 'done') {
        const result = event.reply;
        if (!result || result.messageId !== data.messageId || typeof result.kind !== 'string' ||
            typeof result.text !== 'string') throw interrupted();
        reply = result;
      } else if (event.type !== 'start') {
        if (typeof event.text !== 'string') throw interrupted();
        stream.onEvent(event);
      }
    }

    function chunk({data:buffer}) {
      if (settled || invalid || reply) return;
      try {
        const bytes = new Uint8Array(buffer);
        size += bytes.length;
        if (size > 1024 * 1024) return stop(interrupted());
        for (const byte of bytes) {
          if (byte !== 10) { pending.push(byte); continue; }
          line(decode(pending));
          pending = [];
          if (settled || reply) return;
        }
      } catch (error) {
        // 首行也可能是网关的 HTTP 错误正文，等待状态码，避免把 401 误报为断流。
        if (started || error.code === 'SESSION') stop(error.code === 'SESSION' ? error : interrupted());
        else invalid = true;
      }
    }

    function finish() {
      if (settled) return;
      if (!reply || invalid) return stop(interrupted());
      settled = true;
      resolve({body:reply});
    }

    task = wx.request({
      url, method:'POST', data, header:{...header, Accept:'application/x-ndjson'},
      timeout:60000, enableChunked:true, dataType:'text', responseType:'arraybuffer',
      success(res) {
        if (settled) return;
        if (res.statusCode !== 200) {
          let body = res.data;
          try {
            if (body instanceof ArrayBuffer) body = decode(new Uint8Array(body));
            if (typeof body === 'string') body = JSON.parse(body);
          } catch (_) { body = {}; }
          const error = describe({...res, data:body});
          error.noStreamRoute = !started && [404,405,501].includes(res.statusCode);
          return stop(error);
        }
        try {
          // 有些宿主只在 success 提供完整响应，收到过分块时不可再拼一遍。
          if (!size && res.data) {
            if (typeof res.data === 'string') res.data.split('\n').forEach(line);
            else chunk({data:res.data});
          }
          if (pending.length && !invalid) line(decode(pending));
          finish();
        } catch (_) { stop(interrupted()); }
      },
      fail() { finish(); }
    });
    if (task && task.onChunkReceived) task.onChunkReceived(chunk);
  });
}

module.exports = { supported, receive };
