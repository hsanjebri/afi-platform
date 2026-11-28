import { getTranslations } from "next-intl/server";

export default async function Page() {
  const t = await getTranslations("pages");
  return <p className="placeholder" data-testid="dalila-page">{t("dalila")}</p>;
}
