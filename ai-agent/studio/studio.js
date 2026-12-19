"use strict";
const $ = id => document.getElementById(id);
const html = x => String(x ?? "").replace(/[&<>"']/g, ch => "&#" + ch.charCodeAt(0) + ";");
const icons = [
  "M4 4h16v13H9l-5 4z M8 9h8m-8 4h5",
  "M4 5q4-2 8 1 4-3 8-1v14q-4-2-8 1-4-3-8-1z M12 6v14",
  "M4 6h16M4 12h16M4 18h16 M9 4v4m6 2v4m-8 2v4",
  "M4 4v16h17M9 15v-4m5 4V5m5 10V8"
];
const names = ["对话调试","知识库","长期记忆","评测中心"];
document.querySelector("nav").innerHTML = names.map((name,i)=>'<button><svg viewBox="0 0 24 24"><path d="'+icons[i]+'"/></svg>'+name+'</button>').join("");
let page=0, tab=0, session, trace, busy=false, count=0;
const profile=()=>$("profile").value;
const meal=()=>profile()==="meal_ordering";
async function api(path, body) {
  const raw=body instanceof File;
  const r=await fetch("/api/"+profile()+"/"+path,{method: body?"POST":"GET",
    headers:{"X-Studio":"local","Content-Type":raw?"application/octet-stream":"application/json"},
    body: raw?body:JSON.stringify(body)});
  const data=await r.json().catch(()=>({}));
  if(!r.ok) throw new Error(typeof data.detail==="string"?data.detail:"操作未完成，请检查输入后重试");
  return data;
}
async function task(fn) {
  if(busy)return;
  busy=true;
  $("notice").hidden=true;
  document.body.classList.add("busy");
  $("profile").disabled=true;
  try {await fn()} catch(err) {$("notice").textContent=err.message;$("notice").hidden=false}
  finally{busy=false;document.body.classList.remove("busy");$("profile").disabled=false}
}
function stats(items){
  return items.map(([a,b])=>'<div><small>'+html(a)+'</small><strong>'+html(b)+'</strong></div>').join("");
}
function hits(list){
  return list.map(({citation:c,score,vector,lexical,selected},i)=>'<div class="hit'+(selected?' chosen':'')+'">'+
    (selected?'<strong>本轮已引用</strong>':'')+'<b>'+ (i+1)+' · '+html(c.section)+'</b><p>'+html(c.quote)+'</p><small>'+html(c.title)+' · v'+c.version+'</small><p class="scores">精排 '+score+'　词项 '+lexical+'　余弦 '+(vector??"未启用")+'</p></div>').join("")||"<p>本次没有匹配的规则片段。</p>";
}
function tokenCount(totals){
  if(!totals.length)return "未调用";
  if(totals.some(n=>n==null))return totals.some(n=>n!=null)?"计量不全":"未计量";
  return totals.reduce((sum,n)=>sum+n,0);
}
const jsonBlock=value=>"<pre>"+html(JSON.stringify(value,null,2))+"</pre>";
function plannerSummary(p){
  if(!p.live)return "离线规划 · Mock";
  if(!p.calls.length)return p.skipReason||"本轮由本地处理，未调用云端模型";
  const failed=p.calls.filter(c=>c.status!=="ok").length;
  const result=failed?failed+"/"+p.calls.length+" 次失败"+(p.direct?"":"，已回退"):p.calls.length+" 次成功";
  return p.model+" · "+result;
}
function modelDetails({planner,generation}){
  const status={ok:"成功",timeout:"超时",http:"网络或服务错误",invalid:"返回格式异常",
    http_401:"认证失败 (401)",http_403:"拒绝访问 (403)",http_429:"限流或额度不足 (429)"};
  const callLabels={classify_turn:"意图判断",cite_rule:"证据选择",compose_lookup:"查询结果编排",direct_chat:"模型直聊"};
  const mode=planner.direct?"模型直聊":planner.modelDebug?"真实模型调试":planner.live?"按需规划":"离线规划";
  const cloud=tokenCount(planner.calls.map(c=>c.usage?.total));
  const local=tokenCount(generation.prompt?[generation.tokens]:[]);
  return '<p class="usage">云端 Tokens · '+html(cloud)+'　 本机 Tokens · '+html(local)+'</p>'+
    "<b>云端模型 · "+mode+"</b><p>"+html(plannerSummary(planner))+"</p>"+
    planner.calls.map(({name,ms,prompt,input,result,status:s,usage:u},i)=>
      '<div class="call"><b>'+ (i+1)+' · '+html(callLabels[name]||name)+
      '</b><small class="end">'+ms+' ms</small><p class="'+(s==="ok"?"":"problem")+'">'+html(name)+' · '+html(status[s]??s.replace("http_","HTTP "))+(s==="ok"||planner.direct?"":"，已回退")+'</p>'+
      (u?'<small>输入 '+(u.input??"—")+' · 输出 '+(u.output??"—")+' · 共 '+(u.total??"—")+' tokens'+
      (u.cached!=null?"<br>输入含缓存 "+u.cached:"")+(u.reasoning!=null?"　输出含推理 "+u.reasoning:"")+'</small>':'<small>未返回用量</small>')+
      (name==="cite_rule"&&result?.index!=null?'<p>'+(result.index<0?'未选中证据':'模型建议第 '+(result.index+1)+' 个片段，最终引用见「检索片段」')+'</p>':'')+
      (name==="compose_lookup"?(s==="ok"?'<p>模型使用占位符编排回复，查询结果由本机填入。</p>':'<p>编排失败，保留本机查询结果。</p>'):'')+
      (result?jsonBlock(result):"")+'<details><summary>'+(planner.direct?"系统提示词与直聊轮数":"提示词与实际脱敏输入")+'</summary><p>'+html(prompt)+'</p>'+jsonBlock(input)+'</details></div>'
    ).join("")+(planner.direct?"":'<div class="call"><b>本地回答润色</b><p>'+html(generation.status||"未调用本地生成模型")+'</p>'+
    (generation.prompt?'<small>'+html(generation.model)+' · '+generation.ms+' ms · 输入 '+(generation.inputTokens??"—")+' · 输出 '+(generation.outputTokens??"—")+'</small><details><summary>润色提示词</summary><p>'+html(generation.prompt)+'</p></details>':"")+'</div>');
}
const labels={open_window:"读取会话上下文",route:"识别意图",rule:"检索并核对规则",remember:"更新会话",posts:"查询邻里帖子",offers:"筛选餐食",meal_popularity:"统计餐食热度",casual_chat:"生活闲聊",orders:"查询演示订单",book:"生成预订草稿",decline:"安全回复",confirm:"核对预订",compose_lookup:"查询结果编排",direct_chat:"模型直聊"};
const intentName=name=>({idle:"闲置浏览",sams:"拼单浏览",meal_popularity:"餐食热度",rule:"规则问答",offers:"查询菜单",orders:"本人订单",posts:"定向查帖",decline:"拒绝请求"}[name]||name);
function rankScope(scope){
  if(!scope)return "未取得统计范围";
  const span=scope.start===scope.end?scope.start:scope.start+" 至 "+scope.end;
  return html(span)+" · "+({lunch:"午餐",dinner:"晚餐"}[scope.slot]||"全部餐次");
}
function inspect(t, n){
  trace=t;
  if(n!==undefined)$("turn").textContent=n?"第 "+n+" 轮":"";
  [...$("tabs").children].forEach((b,i)=>b.classList.toggle("on",tab===i));
  const totals=t?.planner.calls.map(c=>c.usage?.total);
  $("metrics").innerHTML=t?stats([["意图",intentName(t.intent)],["总耗时",t.ms+" ms"],["云端 Tokens",tokenCount(totals)]]):"";
  const target=$("trace");
  target.scrollTop=0;
  if(!t){target.innerHTML="<p>发送问题后，在这里查看执行过程。</p>";return}
  if(tab===1){target.innerHTML=t.planner.direct?"<p>模型直聊不检索知识库。</p>":hits(t.hits);return}
  if(tab===2){
    if(t.planner.direct){
      const call=t.planner.calls[0];
      target.innerHTML="<b>直聊上下文</b><p>仅发送本次直聊输入及最近直聊上下文，此处只显示轮数。</p>"+jsonBlock(call?.input||{})+"<b>系统提示词</b><p>"+html(call?.prompt)+"</p>";return
    }
    target.innerHTML="<b>会话字段与白名单信号</b><p>仅显示记忆字段名和问题关键词。实际发送内容见「模型调用」。</p>"+jsonBlock(t.context)+"<b>规划提示词模板</b><p>"+html(t.prompt||"使用本地规则规划")+"</p>";return
  }
  if(tab===3){target.innerHTML=modelDetails(t);return}
  target.innerHTML=t.nodes.map(a=>'<div class="step"><b>'+html(labels[a.name]||a.name)+'</b><small class="end">'+a.ms+' ms</small><code>'+html(a.name)+'</code></div>').join("")+
    (t.context.listing?'<div class="line"><b>发帖日期</b><span>'+html(t.context.listing.start?(t.context.listing.start===t.context.listing.end?t.context.listing.start:t.context.listing.start+" 至 "+t.context.listing.end):"当前开放")+'</span></div>':"")+
    t.tools.filter(c=>c.name==="meal_popularity"&&c.scope).map(c=>
      '<div class="line"><b>下单日期</b><span>'+rankScope(c.scope)+'</span></div>'+
      '<small>按有效预订份数排名，排除取消单。</small>').join("")+
    '<div class="line"><b>技能 / 流程</b><code>'+html(t.skill)+'</code></div>'+
    '<div class="line"><b>云端模型</b><button class="link" id="showModel">'+html(plannerSummary(t.planner))+' →</button></div>'+
    (t.generation.status?'<p>'+html(t.generation.status)+'</p>':"")+
    (t.generation.model?'<div class="line"><code>'+html(t.generation.model)+'</code><small>'+html(t.generation.ms)+' ms</small></div>':"")+
    (t.generation.tokens?'<small>输入 '+html(t.generation.inputTokens)+' · 输出 '+html(t.generation.outputTokens)+' tokens</small>':"")+
    '<div class="line"><b>工具调用</b><small>'+t.tools.length+' 次</small></div>'+
    t.tools.map(c=>'<div class="line"><code>'+html(c.name)+'</code><small>'+c.count+' 条 · '+c.ms+' ms</small></div>').join("")+
    (t.hits.length?'<button class="link" id="showHits">查看 '+t.hits.length+' 个检索片段 →</button>':"");
  if($("showHits"))$("showHits").onclick=()=>$("tabs").children[1].click();
  $("showModel").onclick=()=>$("tabs").children[3].click();
}
[...$("tabs").children].forEach((b,i)=>b.onclick=()=>{tab=i;inspect(trace)});
function reset(){
  session=crypto.randomUUID(); count=0; tab=0;
  const direct=$("live").value==="direct";
  $("localPolish").hidden=direct;
  $("history").innerHTML=direct?
    '<div id="welcome"><h3>模型直聊</h3><p>直聊与助手会话相互独立，切换进出直聊都会开启新会话。</p></div>':
    '<div id="welcome"><h3>'+html($("profile").selectedOptions[0].text)+'</h3><p>输入问题或点击下方快捷问题，查看本轮模型调用。</p><button id="demo">查看离线示例</button></div>';
  inspect(null,0);
  $("ask").reset();
  const examples=direct?["写一条邻里聚餐邀请","讲个关于晚饭的笑话"]:
    meal()?["到了取餐点找不到人怎么办？","最近有人转租吗","今晚有什么饭","最近小区里什么吃的最火","今天有什么闲置物品"]:["换货需要准备什么？","退货怎么取货？"];
  if(!direct)$("demo").onclick=()=>task(()=>ask(examples[0],true));
  $("examples").innerHTML=examples.map(q=>"<button>"+q+"</button>").join("");
  [...$("examples").children].forEach(b=>b.onclick=()=>task(()=>ask(b.textContent)));
}
function scrollEnd(){$("history").scrollTop=$("history").scrollHeight}
async function ask(text,example=false){
  if(!text.trim())return;
  const mode=example?"offline":$("live").value;
  const live=mode!=="offline",modelDebug=mode==="debug",direct=mode==="direct";
  const generate=!direct&&!example&&$("generate").checked;
  const box=document.createElement("div");
  box.innerHTML=(example?'<small class="demo">离线示例</small>':"")+'<div class="user">'+html(text)+'</div><p>正在处理…</p>';
  $("history").append(box);scrollEnd();
  const locked=$("live").disabled;
  $("live").disabled=true;
  try{
    const data=await api("chat",{session,text,live,modelDebug,direct,generate});
    $("welcome")?.remove();
    const r=data.reply,n=++count;
    box.lastChild.remove();
    const msg=document.createElement("div");
    msg.className="answer";
    msg.innerHTML='<div class="speaker"><span>✦</span>'+html(direct?data.trace.planner.model:$("profile").selectedOptions[0].text)+'</div><div class="body">'+html(r.text)+'</div>'+
      (r.draft?'<div class="box">演示草稿 · 未下单<br>'+html(r.draft.title)+' × '+r.draft.qty+' · ¥'+(r.draft.totalFen/100).toFixed(2)+'</div>':"")+
      (r.postReferences||[]).map(p=>'<details><summary>示例帖子 · '+html(p.title)+'</summary>'+html(p.quote)+'</details>').join("")+
      r.citations.map(c=>'<details><summary>'+html(c.title)+' · v'+c.version+'</summary><b>'+html(c.section)+'</b><p>'+html(c.quote)+'</p></details>').join("")+
      '<button class="link">第 '+n+' 轮 · '+html(data.trace.skill)+' · '+html(plannerSummary(data.trace.planner))+' ↗</button>';
    msg.querySelector("button").onclick=()=>inspect(data.trace,n);
    const g=data.trace.generation;
    if(g.status && g.prompt){
      const badge=document.createElement("small");
      badge.className="method";
      badge.textContent=g.status;
      msg.append(badge);
    }
    box.append(msg);inspect(data.trace,n);scrollEnd();
  }catch(err){box.remove();throw err}
  finally{$("live").disabled=locked}
}
$("ask").onsubmit=e=>{e.preventDefault();task(async()=>{const el=e.target.querySelector("textarea");const text=el.value;await ask(text);if(el.value===text)el.value=""})};
$("ask").querySelector("textarea").onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();$("ask").requestSubmit()}};
function navigate(i){
  page=i;
  document.querySelector("h1").textContent=names[i];
  document.querySelectorAll("nav button").forEach((b,j)=>b.classList.toggle("selected",i===j));
  $("chat").hidden=i!==0;$("panel").hidden=i===0;$("reset").hidden=i!==0;
  $("panel").replaceChildren();
  if(i)return [null,knowledge,memory,evaluation][i]();
}
document.querySelectorAll("nav button").forEach((b,i)=>b.onclick=()=>task(()=>navigate(i)));
$("reset").onclick=()=>task(reset);
$("profile").onchange=()=>task(async()=>{reset();await navigate(page)});
async function initModel(){
  const toggle=$("generate"),mode=$("live");
  const notes={
    debug:"发送或点击快捷问题时，仅向云端发送脱敏信息。调用 API 会产生费用。",
    auto:"仅在需要规划时向云端发送脱敏信息。调用 API 会产生费用。",
    offline:"仅使用本地规则规划，不调用云端 API。"
  };
  try {
    const state=await api("model");
    notes.direct="本次输入及最近 3 轮直聊会发给 "+state.planner.model+"，请勿输入隐私信息。按量计费，不调用工具。";
    mode.disabled=!state.planner.ready;
    mode.value=state.planner.ready?"debug":"offline";
    let wasDirect=false;
    mode.onchange=()=>{
      $("plannerName").textContent=mode.disabled?"云端模型不可用":mode.value==="offline"?"本地规则":state.planner.model;
      $("liveNote").textContent=mode.disabled?"请在 ai-agent/.env 配置云端模型后刷新。":notes[mode.value];
      const direct=mode.value==="direct";
      if(direct!==wasDirect){wasDirect=direct;reset()}
    };
    mode.onchange();
    $("model").textContent=state.ready?"本地润色 · "+state.model:"本地润色未启用";
    toggle.disabled=!state.ready;
    toggle.checked=state.ready && state.enabled && !state.planner.ready;
  }catch{
    mode.disabled=true;mode.value="offline";
    $("plannerName").textContent="云端模型不可用";
    $("liveNote").textContent="无法读取模型配置，请检查服务后刷新。";
    $("model").textContent="本地润色不可用";
    toggle.disabled=true;toggle.checked=false;
  }
}
reset();navigate(0);task(initModel);
async function knowledge(){
  const data=await api("documents");
  $("panel").innerHTML='<div class="split"><div><article><h2>导入知识</h2><p>仅导入可公开的演示资料。确认后可在当前助手中提问。</p><label class="drop">选择文件或拖放到这里<input id="file" type="file" accept=".txt,.md,.markdown,.pdf,.docx">TXT · Markdown · DOCX · 文字 PDF　≤ 4 MB</label><div id="preview"></div></article><article><h2>检索测试</h2><small>'+html(data.encoder)+'</small><form id="search"><input type="text" maxlength="500" required placeholder="输入要检索的问题"><button class="primary">检索片段</button></form><div id="results"></div></article></div><article><h2>已发布到沙盒 · '+data.documents.length+'</h2>'+
    data.documents.map((d,i)=>'<div class="line"><span>'+html(d.title)+' <small>v'+d.version+'</small></span>'+(d.docId.startsWith("upload-")?'<button data-index="'+i+'">撤回</button>':'<small>内置</small>')+'</div>').join("")+'</article></div>';
  document.querySelectorAll("[data-index]").forEach(b=>b.onclick=()=>task(async()=>{
    const d=data.documents[b.dataset.index];
    if(confirm("从沙盒撤回《"+d.title+"》？")){await api("withdraw/"+d.docId+"/"+d.version,{});reset();await knowledge()}
  }));
  const upload=f=>task(async()=>{
    $("preview").replaceChildren();
    if(!f || f.size>4194304)throw new Error("请选择 4 MB 内的文件");
    const d=await api("preview?filename="+encodeURIComponent(f.name),f);
    $("preview").innerHTML='<b>'+html(d.title)+' · '+d.chunks.length+' 个片段</b>'+d.chunks.map(([s,t],i)=>'<div class="hit">'+(i+1)+' · '+html(s)+'<p>'+html(t)+'</p></div>').join("")+
    (d.duplicate?'<p>已存在相同内容，未重复入库。</p>':'<button class="primary" id="publish">已审核，发布到沙盒</button>')+' <button id="export">导出草稿</button>';
    $("export").onclick=()=>{
      const link=document.createElement("a");
      link.href=URL.createObjectURL(new Blob([JSON.stringify({title:d.title,sections:d.sections},null,2)],{type:"application/json"}));
      link.download="draft.json";link.click();setTimeout(()=>URL.revokeObjectURL(link.href),5000);
    };
    if($("publish"))$("publish").onclick=()=>task(async()=>{await api("publish/"+d.token,{});reset();await knowledge()});
  });
  $("file").onchange=e=>upload(e.target.files[0]);
  const drop=document.querySelector(".drop");
  drop.ondragover=e=>e.preventDefault();
  drop.ondrop=e=>{e.preventDefault();upload(e.dataTransfer.files[0])};
  $("search").onsubmit=e=>{e.preventDefault();task(async()=>{$("results").innerHTML=hits(await api("search",{text:e.target.elements[0].value,session}))})};
}
async function memory(note=""){
  if(!meal()){$("panel").innerHTML="<article>售后助手不读取或记录饮食偏好。</article>";return}
  const d=await api("preferences");
  $("panel").innerHTML='<article><h2>饮食偏好</h2><p>当前演示用户 · 跨会话保留。仅按菜名筛选和排序，无法确认具体配料。</p>'+
    Object.entries(d.choices).map(([key,label])=>'<label class="box"><input type="checkbox" value="'+html(key)+'" '+(d.values.includes(key)?"checked":"")+'>'+html(label)+'</label>').join("")+
    '<p>也可以说「记住我不吃香菜，平时喜欢清淡一点」。新会话中试试「今天有什么好吃的？」</p><button id="save" class="primary">保存偏好</button> <button id="clear">全部清空</button><p role="status">'+html(note)+'</p></article>';
  const write=values=>task(async()=>{await api("preferences",values);await memory(values.length?"已保存":"已清空")});
  $("save").onclick=()=>write([...document.querySelectorAll("#panel input:checked")].map(x=>x.value));
  $("clear").onclick=()=>write([]);
}
async function evaluation(){
  const reports=await api("reports");
  const latest=await fetch("/api/local-answers",{headers:{"X-Studio":"local"}}).then(r=>r.ok?r.json():null);
  $("panel").innerHTML='<article><div class="line"><h2>自动化回归</h2><button class="primary" id="run">运行评测</button></div><p>独立临时库 · 内置样本 · Mock 规划 · 不使用上传文档、个人偏好和生成模型</p><select aria-label="历史报告" id="versions" '+(reports.length?"":"hidden")+'>'+reports.map(d=>'<option>'+html(d.at.slice(0,19).replace("T"," "))+' · '+d.passed+'/'+d.total+' · '+html(d.backend)+'</option>').join("")+'</select></article><div id="report"></div>';
  if(latest){
    const s=latest.summary;
    const model=latest.rows.find(r=>r.model)?.model;
    const panel=document.createElement("article");
    panel.id="comparison";
    panel.innerHTML='<h2>本地模型对照 · 两套助手</h2><p>'+html(model)+' · '+html(latest.at.slice(0,19).replace("T"," "))+' · 仅内置样本</p>'+
      '<div class="stats">'+stats([["引用与分流",s.passed+" / "+s.total],["实际调用",s.generated+" 次"],["单轮中位耗时",s.medianTurnMs+" ms"],["改写通过",s.changed+" 条"],["保留原文",s.unchanged+" 条"],["拦截并回退",s.rejected+" 条"]])+'</div>'+
      '<details><summary>逐题对照原文与最终回答</summary>'+
      latest.rows.map(r=>'<details><summary>'+html(r.question)+'</summary><p>'+html(r.mode?r.status:"无需调用模型")+' · '+html(r.totalMs)+' ms</p><b>原回复</b><p>'+html(r.before)+'</p><b>最终回复</b><p>'+html(r.after)+'</p></details>').join("")+
      '</details><small>常规回归不会调用模型。需要更新对照时，运行 eval/local_answers.py。</small>';
    $("panel").prepend(panel);
  }
  function render(d){
    if(!d){$("report").innerHTML='<article>还没有报告，点击「运行评测」开始。</article>';return}
    const ratio=(filter,err)=>{const rows=d.rows.filter(filter);return rows.filter(r=>!r.failed.includes(err)).length+" / "+rows.length};
    const intentPanels=Object.entries(d.intents||{}).map(([id,suite])=>{
      const mistakes=suite.rows.filter(r=>!r.ok);
      const title={intent_blind:"调优集",intent_holdout:"首轮留出复测",intent_validation:"第二轮留出复测",intent_sales:"餐食销量与追问",intent_rounds:"多轮纠正和话题切换"}[id]||id;
      return '<article><div class="line"><h2>意图专项 · '+html(title)+'</h2><b>'+suite.passed+' / '+suite.total+'</b></div>'+
        '<p>核对末轮意图、实际工具和全程无预订草稿。'+(id==="intent_rounds"?"多轮题逐轮核对意图。":"")+
        (suite.rows.some(r=>r.expectedScope)?"热度题另核对下单日期与餐次。":"")+'离线评测，不衡量答案内容。</p>'+
        '<details'+(mistakes.length?" open":"")+'><summary>逐题查看 · '+mistakes.length+' 条未命中</summary>'+
        [...mistakes,...suite.rows.filter(r=>r.ok)].map(r=>'<details><summary>'+ (r.ok?"通过":"未命中")+' · '+html(r.messages.join(" → "))+'</summary><p>预期 '+html(intentName(r.expected))+' · 实际 '+html(intentName(r.actual))+'</p>'+
          (r.prior?'<p>前序预期 '+html(r.expectedPrior.map(intentName).join(" → "))+'<br>前序实际 '+html(r.prior.map(intentName).join(" → "))+'</p>':"")+
          (r.expectedScope?'<p>预期范围 '+rankScope(r.expectedScope)+'<br>实际范围 '+rankScope(r.scope)+'</p>':"")+
          '<code>'+html(r.tools.join(" → ")||"未调用工具")+'</code></details>').join("")+'</details></article>';
    }).join("");
    $("report").innerHTML=intentPanels+'<article><div class="stats">'+stats([["常规回归",d.passed+" / "+d.total],["工具顺序",ratio(r=>!r.retrieval,"工具顺序")],["有依据引用",ratio(r=>r.citation,"引用")],["回复类型",ratio(r=>!r.retrieval,"回复类型")],["耗时中位数",d.median+" ms"],["检索模式",d.backend]])+'</div></article><article><h2>逐题结果</h2>'+
    d.rows.map(r=>'<details><summary>'+html(r.failed.length?"未通过 · "+r.failed.join("、"):"通过")+'　'+html(r.text)+'</summary><p>'+html(r.retrieval?"检索":"对话")+' · 预期 '+html(r.expected)+' · 实际 '+html(r.actual)+' · '+r.ms+' ms</p>'+html(r.answer)+'</details>').join("")+'</article>';
  }
  $("versions").onchange=e=>render(reports[e.target.selectedIndex]);
  render(reports[0]);
  $("run").onclick=()=>task(async()=>{$("run").textContent="评测中…";try{await api("evaluate",{})}finally{await evaluation()}});
}
