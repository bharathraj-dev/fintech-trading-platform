"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { isAuthenticated } from "../lib/auth";
import { Button } from "./ui/Button";

const links = [["/dashboard", "Dashboard"], ["/markets", "Markets"], ["/history", "History"], ["/orders", "Orders"], ["/portfolio", "Portfolio"], ["/funding", "Funding"], ["/notifications", "Notifications"], ["/learn", "Learn"], ["/assistant", "Assistant"], ["/account", "Account"]];

export function AppShell({ children }: { children: ReactNode }) {
    const pathname = usePathname();
    const router = useRouter();
    const [isAdmin, setIsAdmin] = useState(false);
    useEffect(() => { if (!isAuthenticated()) { router.replace("/login"); return; } const handleExpired = () => router.push("/login"); window.addEventListener("northstar:auth-expired", handleExpired); return () => window.removeEventListener("northstar:auth-expired", handleExpired); }, [router]);
    // The role decides whether the operator entry point is offered; the endpoints behind
    // it enforce the same rule, so hiding the link is not what protects the console.
    useEffect(() => { if (!isAuthenticated()) return; let active = true; api.getProfile().then((profile) => { if (active) setIsAdmin(profile?.role === "admin"); }).catch(() => undefined); return () => { active = false; }; }, []);
    const visible = isAdmin ? [...links, ["/admin", "Admin"]] : links;
    return <div className="shell"><aside className="sidebar"><Link className="brand" href="/dashboard">Northstar<small>simulated markets</small></Link><nav className="nav">{visible.map(([href, label]) => <Link className={pathname.startsWith(href) ? "active" : ""} href={href} key={href}>{label}</Link>)}</nav><Button className="secondary" onClick={() => { void api.logout().finally(() => router.push("/login")); }}>Sign out</Button></aside><main className="main">{children}</main></div>;
}
