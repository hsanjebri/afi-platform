/**
 * The screen's own words, in French and Arabic. Only the chrome lives here: the labels, answers, scores and
 * « simulé » flags of Dalila come from the API and are rendered as written (`labelOf`), never translated or
 * rewritten by the app. `{name}` marks a value filled in by `t`.
 */
import type { Lang } from "./dalila";

export type CopyKey =
  | "start"
  | "consentTitle"
  | "consentBody"
  | "consentAccept"
  | "listening"
  | "transcriptHeard"
  | "send"
  | "cancel"
  | "handsFree"
  | "handsFreeOn"
  | "handsFreeOff"
  | "voiceHeard"
  | "heardBeforeSend"
  | "simulated"
  | "modelWritten"
  | "codeWritten"
  | "errorConsent"
  | "errorRateLimit"
  | "errorTooLong"
  | "errorAudio"
  | "errorUnavailable"
  | "errorNetwork"
  | "errorInvalid"
  | "retry"
  | "forget"
  | "settings"
  | "language"
  | "apiMissing"
  | "candidates"
  | "noAudio"
  | "appName";

export const COPY: Record<Lang, Record<CopyKey, string>> = {
  fr: {
    start: "Commencer",
    consentTitle: "Avant de parler",
    consentBody:
      "Le micro n’écoute que lorsque vous le décidez. Votre voix est envoyée à la plateforme pour être transcrite, puis le texte vous est montré avant d’être utilisé. L’application ne garde ni l’audio ni la transcription.",
    consentAccept: "J’ai compris, activer le micro",
    listening: "Je vous écoute…",
    transcriptHeard: "J’ai compris : « {text} »",
    send: "Envoyer",
    cancel: "Annuler",
    handsFree: "Mains libres",
    handsFreeOn: "Mains libres activé : envoi dans {n} s",
    handsFreeOff: "Mains libres désactivé",
    voiceHeard: "Ce que Dalila a entendu",
    heardBeforeSend: "Vérifiez le texte avant l’envoi.",
    simulated: "« simulé »",
    modelWritten: "Introduction écrite par le modèle, cartes calculées par la plateforme",
    codeWritten: "Réponse écrite par la plateforme",
    errorConsent: "Le consentement vocal est nécessaire pour utiliser le micro.",
    errorRateLimit: "Trop de demandes vocales : réessayez dans une minute.",
    errorTooLong: "Enregistrement trop long : parlez moins de 30 secondes.",
    errorAudio: "Le format audio n’a pas été accepté. Réessayez.",
    errorUnavailable: "Le service ne répond pas pour le moment. Réessayez dans un instant.",
    errorNetwork: "Pas de connexion à la plateforme. Vérifiez le réseau.",
    errorInvalid: "La demande n’a pas été comprise. Choisissez un bouton ou reformulez.",
    retry: "Réessayer",
    forget: "Oublier cette conversation",
    settings: "Réglages",
    language: "Langue",
    apiMissing:
      "L’adresse de l’API n’est pas configurée (EXPO_PUBLIC_API_URL). Elle doit être joignable depuis ce téléphone.",
    candidates: "{n} lots correspondent à votre demande.",
    noAudio: "Réponse affichée sans voix.",
    appName: "Dalila",
  },
  ar: {
    start: "ابدأوا",
    consentTitle: "قبل التحدث",
    consentBody:
      "لا يستمع الميكروفون إلا عندما تقرّرون ذلك. يُرسل صوتكم إلى المنصة لتحويله إلى نص، ثم يُعرض عليكم النص قبل استعماله. لا يحتفظ التطبيق بالصوت ولا بالنص.",
    consentAccept: "فهمت، تفعيل الميكروفون",
    listening: "أستمع إليكم…",
    transcriptHeard: "فهمتُ: «{text}»",
    send: "إرسال",
    cancel: "إلغاء",
    handsFree: "دون استعمال اليدين",
    handsFreeOn: "وضع دون استعمال اليدين مفعّل: الإرسال بعد {n} ث",
    handsFreeOff: "وضع دون استعمال اليدين متوقف",
    voiceHeard: "ما سمعته دليلة",
    heardBeforeSend: "تحققوا من النص قبل الإرسال.",
    simulated: "« محاكاة »",
    modelWritten: "مقدمة كتبها النموذج، والبطاقات حسبتها المنصة",
    codeWritten: "جواب أعدّته المنصة",
    errorConsent: "الموافقة الصوتية لازمة لاستعمال الميكروفون.",
    errorRateLimit: "طلبات صوتية كثيرة: أعيدوا المحاولة بعد دقيقة.",
    errorTooLong: "التسجيل طويل جدا: تحدثوا أقل من 30 ثانية.",
    errorAudio: "لم تُقبل صيغة الصوت. أعيدوا المحاولة.",
    errorUnavailable: "الخدمة لا تستجيب حاليا. أعيدوا المحاولة بعد قليل.",
    errorNetwork: "لا اتصال بالمنصة. تحققوا من الشبكة.",
    errorInvalid: "لم يُفهم الطلب. اختاروا أحد الأزرار أو أعيدوا الصياغة.",
    retry: "إعادة المحاولة",
    forget: "نسيان هذه المحادثة",
    settings: "الإعدادات",
    language: "اللغة",
    apiMissing:
      "عنوان الواجهة غير مضبوط (EXPO_PUBLIC_API_URL). يجب أن يكون الوصول إليه ممكنا من هذا الهاتف.",
    candidates: "{n} أقساط مطابقة لطلبكم.",
    noAudio: "الجواب معروض دون صوت.",
    appName: "دليلة",
  },
};

/** The text of `key` in `lang`, with each `{name}` replaced by its value (left as written when none is given). */
export function t(lang: Lang, key: CopyKey, values: Record<string, string | number> = {}): string {
  return COPY[lang][key].replace(/\{(\w+)\}/g, (whole, name: string) =>
    Object.prototype.hasOwnProperty.call(values, name) ? String(values[name]) : whole,
  );
}

/** Arabic is written right to left; the screen sets the direction per component, never globally. */
export function isRtl(lang: Lang): boolean {
  return lang === "ar";
}
