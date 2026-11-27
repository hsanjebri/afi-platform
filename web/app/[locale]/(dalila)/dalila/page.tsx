import { getTranslations } from "next-intl/server";

export default async function Page() {
  const t = await getTranslations("pages");
  return <p className="placeholder">{t("dalila")}</p>;
}
