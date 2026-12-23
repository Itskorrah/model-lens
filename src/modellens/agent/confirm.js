// Enhance the original confirmation view without changing the v1 report digest.
const metric=cfg.objective;
if(score && ['tokens','latency_ms','balanced','estimated_usd'].includes(metric)){
 const key=metric==='balanced'?'tokens':metric;
 const x=base.resources[key], y=score.metrics.resources[key];
 const unit={tokens:'Tokens',latency_ms:'Agent ms',estimated_usd:'Estimated API USD'}[key];
 const format=key==='estimated_usd'?money:num;
 $('hero').querySelector('.stats').children[2].outerHTML=stat(unit+' saved', x && y!=null?pct(1-y/x):'Unknown',format(x)+' → '+format(y)+' / attempt');
}
$('changes').insertAdjacentHTML('beforeend','<p>Original content SHA-256</p>'+pre(JSON.stringify(variants[0].instructions,null,2))+'<p>Review the complete change. Reverse an applied patch with git apply --reverse proposed.patch. Restore previous model and effort settings separately.</p>');
if(!sim)$('source').textContent=cfg.provider+' · '+cfg.auth+' · '+cfg.mode+' · '+e.design.backend;
const show=inspect;
inspect=function(t,n,focus){
 show(t,n,focus);
 const panels=$('inspect').querySelectorAll('details');
 rows(t,n).forEach((a,i)=>{
  if(!panels[i])return;
  for(const call of a.calls){
   const report='<p>Reported model '+esc(call.model||'unverified')+' · Effort '+esc(call.effort||'unverified')+'</p>';
   const events=(call.events||[]).map(x=>'<li>'+esc(x.program)+' · '+esc(x.kind)+' · '+(x.ok?'OK':'Failed')+' · '+num(x.ms)+' ms · '+esc(x.paths.join(', '))+'</li>');
   panels[i].insertAdjacentHTML('beforeend',report+'<ol>'+events.join('')+'</ol>');
  }
 });
};
