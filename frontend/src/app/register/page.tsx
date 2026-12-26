import { redirect } from "next/navigation";

/** The old address of the sign-up page. */
export default function RegisterPage() {
  redirect("/signup");
}
