'use strict';
const tokenField=document.getElementById('reset-token');
if(tokenField){tokenField.value=new URLSearchParams(location.hash.slice(1)).get('token')||tokenField.value;history.replaceState(null,'',location.pathname);}
