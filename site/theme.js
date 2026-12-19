// Sets the saved theme before the page paints, so light-mode users don't see a dark flash.
(function(){var t=null;try{t=JSON.parse(localStorage.getItem('arena.theme'))}catch(e){}if(t==='light')document.documentElement.setAttribute('data-theme','light')})();
