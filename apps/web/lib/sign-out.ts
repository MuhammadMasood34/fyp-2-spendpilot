import { chosenOrganization, heldInvitation } from "@/lib/stored";
import { supabase } from "@/lib/supabase";

/** Sign out on this device and forget what belonged to the person. */
export async function signOut() {
  chosenOrganization.write(null);
  heldInvitation.write(null);
  await supabase().auth.signOut({ scope: "local" });
}
