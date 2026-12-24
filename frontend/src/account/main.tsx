import { mount } from "../lib/mount";
import "../landscape/landscape.css";
import "../activity/activity.css";
import "../templates/templates.css";
import "../lib/forms.css";
import { AccountPage } from "./AccountPage";
import { SecondFactorSetupPage } from "./SecurityKeys";

mount((boot) => (boot.page === "second_factor" ? <SecondFactorSetupPage /> : <AccountPage />));
