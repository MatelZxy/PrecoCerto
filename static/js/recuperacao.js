'use strict';
const tokenField=document.getElementById('reset-token');
if(tokenField){tokenField.value=new URLSearchParams(location.hash.slice(1)).get('token')||'';history.replaceState(null,'',location.pathname);}
