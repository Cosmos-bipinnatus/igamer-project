document.addEventListener('DOMContentLoaded',()=>{
  const form=document.getElementById('siteFeedbackForm');
  const status=document.getElementById('siteFeedbackStatus');
  const submit=document.getElementById('siteFeedbackSubmit');
  let invalidTimer;
  form.addEventListener('invalid',()=>{
    clearTimeout(invalidTimer);
    invalidTimer=setTimeout(()=>UITracker.track('form_invalid','feedback_form',{field:'feedback'}),50);
  },true);
  form.addEventListener('submit',async e=>{
    e.preventDefault();
    const rating=new FormData(form).get('rating');
    const comment=document.getElementById('siteFeedbackComment').value.trim();
    if(!rating || !comment || comment.length>2000){status.textContent='請選擇評價並填寫 1～2000 字意見。';UITracker.track('form_invalid','feedback_form',{field:'feedback'});return;}
    submit.disabled=true;status.textContent='傳送中…';
    try{
      const payload={
        page_id:window.IGAMER_PAGE,
        rating,
        comment,
        test_phase:window.UITracker?.getPhase?.()||'',
        game_id:window.IGAMER_GAME_ID>0?window.IGAMER_GAME_ID:null,
      };
      const result=await postJson('/api/feedback/',payload);
      if(!result.success)throw new Error('儲存失敗');
      UITracker.track('form_validated','feedback_form',{field:'feedback'});
      UITracker.track('button_click','submit_feedback',{rating});
      form.reset();status.textContent=`回饋已儲存，紀錄編號 #${result.id}，謝謝你的建議！`;
    }catch(err){
      UITracker.track('form_invalid','feedback_form',{field:'feedback'});
      status.textContent=err.message;
    }
    finally{submit.disabled=false;}
  });
});
