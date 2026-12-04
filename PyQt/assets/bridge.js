/* MSP Graph Desktop —— 注入到网页主世界的桥接脚本。
 *
 * 这段脚本只做“增强”，不修改 HTML 的 DOM 结构或业务逻辑：
 *   - 等待 qwebchannel.js 就绪，连接名为 shell 的 Python 对象；
 *   - 暴露 window.mspShell / window.mspShellInfo；
 *   - 在 <html> 上标记 msp-qt-shell，并广播 msp-shell-ready 事件。
 */
(() => {
  'use strict';

  if (window.__mspShellBooted) return;
  window.__mspShellBooted = true;

  let attached = false;
  let attempts = 0;

  function markShell() {
    document.documentElement.classList.add('msp-qt-shell');
    document.documentElement.dataset.mspShell = 'qt';
  }

  function attach() {
    if (attached) return;
    attempts += 1;

    if (typeof QWebChannel === 'undefined' || !window.qt || !qt.webChannelTransport) {
      if (attempts < 60) {
        window.setTimeout(attach, 100);
      } else {
        console.warn('[MSP Shell] QWebChannel 未就绪，桌面桥已跳过');
      }
      return;
    }

    try {
      new QWebChannel(qt.webChannelTransport, (channel) => {
        if (!channel || !channel.objects || !channel.objects.shell) {
          console.warn('[MSP Shell] 没有找到 shell 对象');
          return;
        }
        attached = true;
        window.mspShell = channel.objects.shell;
        window.dispatchEvent(new CustomEvent('msp-shell-ready', {
          detail: { shell: channel.objects.shell },
        }));

        // appInfo 是同步返回的槽，Qt 会把它包成回调；拿到的信息缓存一份。
        try {
          window.mspShell.appInfo((info) => {
            window.mspShellInfo = info;
          });
        } catch (error) {
          console.debug('[MSP Shell] appInfo 不可用', error);
        }

        try {
          window.mspShell.shellReady();
        } catch (error) {
          console.debug('[MSP Shell] shellReady 调用失败', error);
        }
        console.info('[MSP Shell] 桌面桥已连接');
      });
    } catch (error) {
      console.warn('[MSP Shell] QWebChannel 连接失败', error);
    }
  }

  markShell();
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', attach, { once: true });
  } else {
    attach();
  }
})();
