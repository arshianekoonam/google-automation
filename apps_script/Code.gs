/**
 * Google Automation — Serverless Gmail-to-Telegram Academic & Immigration Monitor
 *
 * Alternative zero-server mode: runs directly inside your Google Account via
 * https://script.google.com on a time-driven trigger (every 5 minutes).
 *
 * Setup:
 * 1. Create a new project at https://script.google.com while signed into your Gmail.
 * 2. Paste this file into Code.gs.
 * 3. Open Project Settings -> Script Properties and add:
 *      TELEGRAM_BOT_TOKEN = <your @BotFather token>
 *      TELEGRAM_CHAT_ID   = <your numeric Telegram user ID>
 * 4. Run `installTrigger()` once and grant Gmail + external request permissions.
 */

var WATCHED_DOMAINS = [
  'migri.fi', 'enterfinland.fi', 'opintopolku.fi', 'studyinfo.fi',
  'udi.no', 'fsweb.no', 'universitaly.it', 'esteri.it', 'vfsglobal.com',
  'migrationsverket.se', 'universityadmissions.se', 'nyidanmark.dk',
  'aalto.fi', 'helsinki.fi', 'tuni.fi', 'oulu.fi', 'lut.fi',
  'polimi.it', 'polito.it', 'unibo.it', 'unipd.it', 'uniroma1.it',
  'ntnu.no', 'uio.no', 'uib.no', 'kth.se', 'chalmers.se',
  'idp.com', 'ielts.org', 'britishcouncil.org', 'ets.org'
];

var KEYWORDS = [
  'admission offer', 'conditional offer', 'unconditional offer',
  'decision has been made', 'residence permit', 'request for further information',
  'interview invitation', 'scholarship', 'visa', 'biometric', 'passport',
  'universitaly', 'migri', 'enter finland', 'soknadsweb', 'pre-enrollment'
];

var PROCESSED_LABEL = 'TG_Alerted';

function checkAcademicEmails() {
  var props = PropertiesService.getScriptProperties();
  var token = props.getProperty('TELEGRAM_BOT_TOKEN');
  var chatId = props.getProperty('TELEGRAM_CHAT_ID');
  if (!token || !chatId) {
    throw new Error('Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in Script Properties.');
  }

  var label = GmailApp.getUserLabelByName(PROCESSED_LABEL) || GmailApp.createLabel(PROCESSED_LABEL);
  var threads = GmailApp.search('newer_than:2d -label:' + PROCESSED_LABEL, 0, 25);

  for (var i = 0; i < threads.length; i++) {
    var thread = threads[i];
    var messages = thread.getMessages();
    var msg = messages[messages.length - 1];
    var sender = (msg.getFrom() || '').toLowerCase();
    var subject = msg.getSubject() || '(No Subject)';
    var body = (msg.getPlainBody() || '').slice(0, 1500).toLowerCase();
    var combined = subject.toLowerCase() + ' ' + body;

    var matched = false;
    for (var d = 0; d < WATCHED_DOMAINS.length; d++) {
      if (sender.indexOf(WATCHED_DOMAINS[d]) !== -1) {
        matched = true;
        break;
      }
    }
    if (!matched) {
      for (var k = 0; k < KEYWORDS.length; k++) {
        if (combined.indexOf(KEYWORDS[k]) !== -1) {
          matched = true;
          break;
        }
      }
    }

    if (matched) {
      var snippet = (msg.getPlainBody() || '').replace(/\s+/g, ' ').slice(0, 350);
      var text = [
        '🎓 <b>Academic / Visa Gmail Alert</b>',
        '',
        '📩 <b>Subject:</b> ' + escapeHtml_(subject),
        '👤 <b>From:</b> <code>' + escapeHtml_(msg.getFrom()) + '</code>',
        '🕒 <b>Date:</b> ' + msg.getDate().toUTCString(),
        '',
        '📝 <b>Preview:</b>\n<blockquote>' + escapeHtml_(snippet) + '</blockquote>',
        '',
        '🔗 <a href="https://mail.google.com/mail/u/0/#inbox/' + thread.getId() + '">Open in Gmail</a>'
      ].join('\n');

      UrlFetchApp.fetch('https://api.telegram.org/bot' + token + '/sendMessage', {
        method: 'post',
        contentType: 'application/json',
        payload: JSON.stringify({
          chat_id: chatId,
          text: text,
          parse_mode: 'HTML',
          disable_web_page_preview: true
        })
      });
    }

    thread.addLabel(label);
  }
}

function installTrigger() {
  var triggers = ScriptApp.getProjectTriggers();
  for (var i = 0; i < triggers.length; i++) {
    if (triggers[i].getHandlerFunction() === 'checkAcademicEmails') {
      ScriptApp.deleteTrigger(triggers[i]);
    }
  }
  ScriptApp.newTrigger('checkAcademicEmails').timeBased().everyMinutes(5).create();
}

function escapeHtml_(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}
