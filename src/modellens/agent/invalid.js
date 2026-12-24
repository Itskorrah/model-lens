if(d.verdict==='Invalid'){
 /*INSPECT*/
 const graded=a=>a.status==='graded'&&a.checks.length===2&&a.checks.every(k=>['passed','assertion'].includes(k.status));
 const tested=e.attempts.filter(graded), passes=tested.filter(status).length;
 $('hero').innerHTML='<div class="label">Invalid · '+esc(c.provider)+' · '+esc(c.mode)+'</div><h1>Comparison blocked</h1><p>'+esc(d.reason)+'</p><div class="stats">'+
  stat('Recorded attempts',e.attempts.length,'across '+tasks.length+' tasks')+
  stat('Graded',tested.length,'both checks completed')+
  stat('Passed',passes,'of '+tested.length+' graded')+
  stat('Ungraded',e.attempts.length-tested.length,'excluded from comparison')+'</div>'+
  '<div class="tip">No ranking or savings estimate. An ungraded attempt gives no evidence of a code regression.</div>';
 $('resources').parentElement.hidden=true;
 $('compare').innerHTML='<h2>Attempt measurements</h2><p>Input includes cached tokens for Codex. Output includes any reasoning tokens.</p><div class="scroller"><table id="ranking" aria-label="Attempt measurements"></table></div>';
 function total(a,key){
  return a.calls.some(x=>x[key]==null)?null:a.calls.reduce((n,x)=>n+x[key],0);
 }
 $('ranking').innerHTML='<thead><tr>'+['Task','Profile','Outcome','Input','Cached','Output','Reasoning','Agent time'].map(k=>'<th>'+k+'</th>').join('')+'</tr></thead><tbody>'+
  e.attempts.map(a=>'<tr><th scope="row">'+esc(a.task)+'</th><td>'+title(a.profile)+'</td><td>'+(graded(a)?(status(a)?'Passed':'Failed'):'Ungraded · '+esc(a.status))+'</td>'+
  ['input','cached','output','reasoning'].map(k=>'<td>'+num(total(a,k))+'</td>').join('')+'<td>'+secs(a.ms)+'</td></tr>').join('')+'</tbody>';
 $('challenger').parentElement.hidden=true;
 $('filter').parentElement.hidden=true;
 $('paired').textContent='Select a cell to inspect the recorded attempts and independent checks.';
 $('matrix').innerHTML='<thead><tr><th>Task</th>'+variants.map(v=>'<th>'+title(v.name)+'</th>').join('')+'</tr></thead><tbody>'+
  tasks.map(t=>'<tr><th scope="row">'+esc(t.id)+'</th>'+variants.map(v=>{
    const rows=e.attempts.filter(a=>a.task===t.id&&a.profile===v.name);
    if(!rows.length)return '<td>Missing</td>';
    const valid=rows.length===c.repeats&&rows.every(graded);
    const result=valid?(rows.every(status)?'Pass':'Fail'):'Ungraded';
    return '<td><button class="'+(valid?result.toLowerCase():'flag')+'" data-t="'+esc(t.id)+'" data-n="'+esc(v.name)+'" aria-label="'+esc(t.id+' '+v.name+' '+result)+'">'+result+'</button></td>';
  }).join('')+'</tr>').join('')+'</tbody>';
 for(const b of document.querySelectorAll('#matrix button'))b.onclick=()=>inspect(tasks.find(t=>t.id===b.dataset.t),b.dataset.n,true);
 const first=e.attempts.find(a=>!graded(a))||e.attempts[0];
 if(first)inspect(tasks.find(t=>t.id===first.task),first.profile,false);
 $('rules').textContent=e.design.adapter+' · '+e.design.runtime+'. Invalid or incomplete observations prevent paired inference. Review ungraded attempts before drawing conclusions.';
}
