// FILE: corpsite-ui/app/admin/system/_components/tabs/UsersTab.tsx
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useCurrentUser } from "@/lib/currentUser";
import { createUser, getEmployees } from "@/app/directory/employees/_lib/api.client";
import { listPlatformRoleCatalog, type PlatformRoleOption } from "@/lib/platformRoleCatalog";
import { suggestPlatformUserLogin } from "@/lib/platformUserLoginSuggestion";

import {
  fetchAdminUsers,
  createDocumentationUser,
  deleteTestAccount,
  fetchTestAccountDeletionPreview,
  forcePasswordChangeAdminUser,
  lockAdminUser,
  mapAdminSystemApiError,
  unlockAdminUser,
  type AdminUser,
  type TestAccountDeletionPreview,
} from "../../_lib/adminSystemApi.client";
import { formatDateTime } from "../../_lib/adminSystemLabels";
import ErrorBanner, { SuccessBanner } from "../shared/ErrorBanner";
import AdminSystemStaffFilterBar, { type AdminSystemStaffFilters } from "../AdminSystemStaffFilterBar";

function userStatusLabel(u: AdminUser): string {
  const parts: string[] = [];
  parts.push(u.is_active === false ? "inactive" : "active");
  if (u.locked_at) parts.push("locked");
  if (u.must_change_password) parts.push("must_change_password");
  return parts.join(" · ");
}

type EmployeeChoice = { employee_id: number; name: string; position: string; unit: string; has_account: boolean };

function createErrorMessage(error: unknown): string {
  const message = mapAdminSystemApiError(error, "Не удалось создать аккаунт");
  if (/Login already exists|Login conflicts|Логин уже занят/i.test(message))
    return "Логин уже занят. Выберите другой.";
  if (/User for this employee already exists/i.test(message))
    return "У выбранного сотрудника уже есть аккаунт.";
  return message;
}

export default function UsersTab() {
  const me = useCurrentUser();
  const canCreate = Number(me?.role_id) === 2 && !me?.is_documentation_viewer;
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [accountType, setAccountType] = useState<"standalone" | "employee">("standalone");
  const [fullName, setFullName] = useState("");
  const [login, setLogin] = useState("");
  const [loginEdited, setLoginEdited] = useState(false);
  const [usersLoaded, setUsersLoaded] = useState(false);
  const [temporaryPassword, setTemporaryPassword] = useState("");
  const [mustChangePassword, setMustChangePassword] = useState(true);
  const [testAccount, setTestAccount] = useState(false);
  const [profileCode, setProfileCode] = useState<"DOCUMENTATION_VIEWER" | "SYSADMIN_ASSISTANT">("DOCUMENTATION_VIEWER");
  const [employeeQuery, setEmployeeQuery] = useState("");
  const [employeeChoices, setEmployeeChoices] = useState<EmployeeChoice[]>([]);
  const [selectedEmployee, setSelectedEmployee] = useState<EmployeeChoice | null>(null);
  const [employeeSearching, setEmployeeSearching] = useState(false);
  const [employeeSearchComplete, setEmployeeSearchComplete] = useState(false);
  const [roleOptions, setRoleOptions] = useState<PlatformRoleOption[]>([]);
  const [roleId, setRoleId] = useState("");
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [listedUsers, setListedUsers] = useState<AdminUser[]>([]);
  const [staffFilters, setStaffFilters] = useState<AdminSystemStaffFilters>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);
  const [deletePreview, setDeletePreview] = useState<TestAccountDeletionPreview | null>(null);
  const [deleteConfirmed, setDeleteConfirmed] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setUsersLoaded(false);
    setError(null);
    try {
      const rows: AdminUser[] = [];
      for (let offset = 0; ; offset += 500) {
        const page = await fetchAdminUsers({ limit: 500, offset });
        rows.push(...page);
        if (page.length < 500) break;
      }
      setUsers(rows);
      if (Object.values(staffFilters).some(Boolean)) {
        const filtered: AdminUser[] = [];
        for (let offset = 0; ; offset += 500) {
          const page = await fetchAdminUsers({ limit: 500, offset, ...staffFilters });
          filtered.push(...page);
          if (page.length < 500) break;
        }
        setListedUsers(filtered);
      } else {
        setListedUsers(rows);
      }
      setUsersLoaded(true);
    } catch (err) {
      setError(mapAdminSystemApiError(err, "Не удалось загрузить пользователей"));
    } finally {
      setLoading(false);
    }
  }, [staffFilters]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!createOpen || accountType !== "employee") return;
    let cancelled = false;
    void listPlatformRoleCatalog().then(rows => {
      if (!cancelled) setRoleOptions(rows.filter(row => !["DOCUMENTATION_VIEWER", "SYSADMIN_ASSISTANT"].includes(row.code)));
    }).catch(() => { if (!cancelled) setError("Не удалось загрузить роли."); });
    return () => { cancelled = true; };
  }, [createOpen, accountType]);

  useEffect(() => {
    if (!createOpen || accountType !== "employee" || employeeQuery.trim().length < 2 || selectedEmployee) {
      setEmployeeChoices([]);
      setEmployeeSearchComplete(false);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => { void (async () => {
      setEmployeeSearching(true);
      try {
        const response = await getEmployees({ status: "active", q: employeeQuery.trim(), limit: 30 });
        if (cancelled) return;
        setEmployeeChoices(response.items.map(row => ({
          employee_id: Number(row.id),
          name: String(row.fio ?? "").trim(),
          position: String(row.position?.name ?? "").trim(),
          unit: String(row.org_unit?.name ?? "").trim(),
          has_account: Boolean(row.user?.user_id),
        })).filter(row => row.employee_id > 0));
        setEmployeeSearchComplete(true);
      } catch { if (!cancelled) setError("Не удалось найти сотрудников."); }
      finally { if (!cancelled) setEmployeeSearching(false); }
    })(); }, 250);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [createOpen, accountType, employeeQuery, selectedEmployee]);

  const nameForLogin = accountType === "employee" ? selectedEmployee?.name ?? "" : fullName;
  useEffect(() => {
    if (createOpen && !loginEdited) setLogin(suggestPlatformUserLogin(nameForLogin));
  }, [createOpen, nameForLogin, loginEdited]);

  const normalizedLogin = login.trim().toLowerCase();
  const loginTaken = Boolean(normalizedLogin) && users.some(user => String(user.login ?? "").trim().toLowerCase() === normalizedLogin);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return listedUsers;
    return listedUsers.filter((u) => {
      const hay = [u.login, u.full_name, String(u.user_id), u.role_name]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }, [listedUsers, search]);

  async function runAction(
    userId: number,
    action: "lock" | "unlock" | "force",
  ): Promise<void> {
    setBusyId(userId);
    setError(null);
    setSuccess(null);
    try {
      if (action === "lock") await lockAdminUser(userId);
      else if (action === "unlock") await unlockAdminUser(userId);
      else await forcePasswordChangeAdminUser(userId);
      setSuccess(`Действие выполнено для user #${userId}`);
      await load();
    } catch (err) {
      const msg = mapAdminSystemApiError(err, "Не удалось выполнить действие");
      if (msg.includes("501") || msg.toLowerCase().includes("not implemented")) {
        setError("Будет реализовано позже.");
      } else {
        setError(msg);
      }
    } finally {
      setBusyId(null);
    }
  }

  async function submitCreate(event: React.FormEvent) {
    event.preventDefault();
    if (creating || !canCreate) return;
    if (!usersLoaded || loginTaken) {
      setError(loginTaken ? "Логин уже занят. Выберите другой." : "Не удалось проверить логин. Обновите список аккаунтов.");
      return;
    }
    setCreating(true); setError(null); setSuccess(null);
    try {
      if (accountType === "employee" && (!selectedEmployee || !roleId)) {
        setError("Выберите сотрудника и роль.");
        return;
      }
      const created = accountType === "standalone"
        ? await createDocumentationUser({ full_name: fullName.trim(), login: login.trim(), temporary_password: temporaryPassword, profile_code: profileCode, must_change_password: mustChangePassword, test_account: testAccount })
        : await createUser({ employee_id: selectedEmployee!.employee_id, role_id: Number(roleId), login: login.trim(), password: temporaryPassword, must_change_password: mustChangePassword, test_account: testAccount });
      setTemporaryPassword(""); setLogin(""); setLoginEdited(false); setFullName(""); setSelectedEmployee(null); setEmployeeQuery(""); setCreateOpen(false); setTestAccount(false);
      setSearch(String(created.login ?? ""));
      setSuccess(`Создан аккаунт ${created.login}.${mustChangePassword ? " При первом входе потребуется сменить пароль." : " Вход доступен с начальным паролем."}`);
      await load();
    } catch (err) {
      setError(createErrorMessage(err));
    } finally { setCreating(false); }
  }

  async function openDeletePreview(userId: number) {
    setBusyId(userId); setDeletePreview(null); setDeleteConfirmed(false); setError(null);
    try { setDeletePreview(await fetchTestAccountDeletionPreview(userId)); }
    catch (err) { setError(mapAdminSystemApiError(err, "Не удалось открыть предпросмотр удаления")); }
    finally { setBusyId(null); }
  }

  async function confirmDelete() {
    if (!deletePreview?.can_delete || !deleteConfirmed) return;
    setBusyId(deletePreview.user_id); setError(null);
    try {
      await deleteTestAccount(deletePreview.user_id, deletePreview.fingerprint);
      setSuccess(`Тестовый аккаунт #${deletePreview.user_id} удалён. Кадровая карточка сохранена.`);
      setDeletePreview(null); setDeleteConfirmed(false);
      await load();
    } catch (err) { setError(mapAdminSystemApiError(err, "Не удалось удалить тестовый аккаунт")); }
    finally { setBusyId(null); }
  }

  return (
    <div className="space-y-4">
      <AdminSystemStaffFilterBar
        capabilities={{ group: true, unit: true, position: true, fio: true }}
        onApply={setStaffFilters}
      />
      <ErrorBanner message={error} />
      <SuccessBanner message={success} />

      {canCreate ? <button type="button" onClick={() => { setCreateOpen(true); setError(null); setLoginEdited(false); setLogin(suggestPlatformUserLogin(accountType === "employee" ? selectedEmployee?.name ?? "" : fullName)); }}
        className="rounded-lg bg-blue-600 px-3 py-2 text-sm text-white">Создать аккаунт</button> : null}
      {canCreate && createOpen ? <form onSubmit={submitCreate} aria-label="Создание аккаунта" className="space-y-3 rounded-lg border p-4">
        <h2 className="font-semibold">Создание аккаунта</h2>
        <label className="block">Тип аккаунта<select value={accountType} onChange={e => { const type = e.target.value as typeof accountType; setAccountType(type); setMustChangePassword(type === "standalone"); setError(null); }} className="ml-2 rounded border p-2 dark:bg-zinc-900">
          <option value="standalone">Самостоятельный профиль для руководства</option>
          <option value="employee">Существующий сотрудник</option>
        </select></label>
        {accountType === "standalone" ? <>
        <label className="block">Профиль<select value={profileCode} onChange={e => setProfileCode(e.target.value as typeof profileCode)} className="ml-2 rounded border p-2 dark:bg-zinc-900">
          <option value="DOCUMENTATION_VIEWER">DOCUMENTATION_VIEWER — просмотр</option>
          <option value="SYSADMIN_ASSISTANT">SYSADMIN_ASSISTANT — Помощник системного администратора</option>
        </select></label>
        <p className="text-sm text-zinc-500">{profileCode === "DOCUMENTATION_VIEWER" ? "Просмотр без сохранения." : "Кадровая поддержка всей организации: личные карточки, процессы, заявления, документы, перенос карточек и Excel. Рабочие контакты всей организации доступны для чтения и Excel-выгрузки. Помощник создаёт, регистрирует и применяет приказы к реальным сотрудникам; удаляет только собственные черновики. Изменение контактов через справочник, справочников, шаблонов, настроек и управление аккаунтами закрыты."} Сотрудник не создаётся.</p>
        <label className="block max-w-3xl">Фамилия, имя, отчество<input required maxLength={200} value={fullName} onChange={e => setFullName(e.target.value)} className="mt-1 block w-full min-w-0 rounded border p-2 dark:bg-zinc-900" /></label>
        </> : <>
          <label className="block">Поиск сотрудника для привязки<input type="search" value={employeeQuery} onChange={e => { setEmployeeQuery(e.target.value); setSelectedEmployee(null); setEmployeeSearchComplete(false); }} placeholder="Введите фамилию или ФИО" className="ml-2 rounded border p-2 dark:bg-zinc-900" /></label>
          {selectedEmployee ? <p>Выбран: {selectedEmployee.name} (#{selectedEmployee.employee_id}) <button type="button" className="underline" onClick={() => setSelectedEmployee(null)}>Сменить</button></p> : <>
            {employeeSearching ? <p>Поиск…</p> : null}
            {employeeSearchComplete && !employeeSearching && employeeChoices.length === 0 ? <p role="status">Сотрудник не найден</p> : null}
            {employeeChoices.length ? <ul className="max-h-44 overflow-auto rounded border">{employeeChoices.map(employee => <li key={employee.employee_id}><button type="button" disabled={employee.has_account} onClick={() => { setSelectedEmployee(employee); setEmployeeQuery(employee.name); }} className="w-full px-2 py-1 text-left disabled:opacity-50">{employee.name} (#{employee.employee_id}){employee.position ? ` · ${employee.position}` : ""}{employee.unit ? ` · ${employee.unit}` : ""}{employee.has_account ? " · аккаунт уже есть" : ""}</button></li>)}</ul> : null}
          </>}
          <label className="block">Роль<select required value={roleId} onChange={e => setRoleId(e.target.value)} className="ml-2 rounded border p-2 dark:bg-zinc-900"><option value="">Выберите роль</option>{roleOptions.map(role => <option key={role.id} value={role.id}>{role.label} ({role.code})</option>)}</select></label>
        </>}
        <label className="block max-w-3xl">Логин<input required maxLength={200} autoComplete="off" value={login} onChange={e => { setLogin(e.target.value); setLoginEdited(true); }} aria-invalid={loginTaken} aria-describedby="account-login-status" className="mt-1 block w-full min-w-0 rounded border p-2 dark:bg-zinc-900" /></label>
        <p id="account-login-status" role="status" className={loginTaken ? "text-sm text-red-700" : "text-sm text-zinc-500"}>{!usersLoaded ? "Проверяем занятость логина…" : loginTaken ? "Логин уже занят. Выберите другой." : normalizedLogin ? "Логин свободен." : "Подсказка: фамилия латиницей, точка, инициалы имени и отчества."}</p>
        <label className="block">Начальный пароль<input required type="password" minLength={8} maxLength={200} autoComplete="new-password" value={temporaryPassword} onChange={e => setTemporaryPassword(e.target.value)} className="ml-2 rounded border p-2 dark:bg-zinc-900" /></label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={mustChangePassword} onChange={e => setMustChangePassword(e.target.checked)} />Требовать смену пароля при первом входе</label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={testAccount} onChange={e => setTestAccount(e.target.checked)} />Тестовый аккаунт (можно удалить после проверки)</label>
        <div className="flex gap-3"><button type="submit" disabled={creating || !usersLoaded || loginTaken} className="rounded bg-blue-600 px-3 py-2 text-white disabled:opacity-50">{creating ? "Создание…" : "Создать аккаунт"}</button>
          <button type="button" disabled={creating} onClick={() => { setCreateOpen(false); setTemporaryPassword(""); }}>Отмена</button></div>
      </form> : null}

      <div className="flex flex-wrap items-center gap-3">
        <input
          type="search"
          placeholder="Поиск аккаунта по фамилии, логину или ID…"
          aria-label="Поиск существующих аккаунтов по фамилии, логину или ID"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="min-w-[220px] rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-600 dark:bg-zinc-900"
        />
        <button
          type="button"
          onClick={() => void load()}
          className="rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-600"
        >
          Обновить
        </button>
      </div>

      {loading ? (
        <p className="text-sm text-zinc-500">Загрузка…</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
          <table className="min-w-full text-sm">
            <thead className="bg-zinc-50 text-left dark:bg-zinc-900">
              <tr>
                <th className="px-3 py-2">ID</th>
                <th className="px-3 py-2">Login</th>
                <th className="px-3 py-2">Имя</th>
                <th className="px-3 py-2">Роль</th>
                <th className="px-3 py-2">Статус</th>
                <th className="px-3 py-2">Действия</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((u) => (
                <tr key={u.user_id} className="border-t border-zinc-100 dark:border-zinc-800">
                  <td className="px-3 py-2">{u.user_id}</td>
                  <td className="px-3 py-2">{u.login ?? "—"}</td>
                  <td className="px-3 py-2">{u.full_name ?? "—"}</td>
                  <td className="px-3 py-2">{u.role_name ?? u.role_id ?? "—"}</td>
                  <td className="px-3 py-2">
                    <span className="text-xs">{userStatusLabel(u)}</span>
                    {u.locked_at ? (
                      <div className="text-xs text-zinc-500">
                        locked {formatDateTime(u.locked_at)}
                        {u.locked_reason ? ` (${u.locked_reason})` : ""}
                      </div>
                    ) : null}
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-1">
                      <button
                        type="button"
                        disabled={busyId === u.user_id}
                        onClick={() => void runAction(u.user_id, "lock")}
                        className="rounded border px-2 py-0.5 text-xs dark:border-zinc-600"
                      >
                        Заблокировать
                      </button>
                      <button
                        type="button"
                        disabled={busyId === u.user_id}
                        onClick={() => void runAction(u.user_id, "unlock")}
                        className="rounded border px-2 py-0.5 text-xs dark:border-zinc-600"
                      >
                        Разблокировать
                      </button>
                      <button
                        type="button"
                        disabled={busyId === u.user_id}
                        onClick={() => void runAction(u.user_id, "force")}
                        className="rounded border px-2 py-0.5 text-xs dark:border-zinc-600"
                      >
                        Требовать смену пароля
                      </button>
                      {canCreate && u.is_test_account ? <button type="button" disabled={busyId === u.user_id}
                        onClick={() => void openDeletePreview(u.user_id)} className="rounded border border-red-500 px-2 py-0.5 text-xs text-red-700">Удалить</button> : null}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {deletePreview ? <section aria-label="Предпросмотр удаления аккаунта" className="space-y-2 rounded-lg border border-red-300 p-4">
        <h2 className="font-semibold">Удаление тестового аккаунта #{deletePreview.user_id} ({deletePreview.login})</h2>
        <p>Будет удалено: {deletePreview.deleted.join("; ")}.</p>
        <p>Сохранится в истории: {deletePreview.preserved.join("; ")}.</p>
        <p>Связанные записи: {deletePreview.dependencies.length ? deletePreview.dependencies.map(item => `${item.table}.${item.column}: ${item.count}`).join("; ") : "нет"}.</p>
        <p>Блокирует удаление: {deletePreview.blockers.length ? deletePreview.blockers.join("; ") : "ничего"}.</p>
        {deletePreview.can_delete ? <label className="flex items-center gap-2"><input type="checkbox" checked={deleteConfirmed} onChange={e => setDeleteConfirmed(e.target.checked)} />Подтверждаю удаление тестового аккаунта</label> : null}
        <div className="flex gap-3"><button type="button" disabled={!deletePreview.can_delete || !deleteConfirmed || busyId === deletePreview.user_id}
          onClick={() => void confirmDelete()} className="rounded bg-red-700 px-3 py-2 text-white disabled:opacity-50">Удалить аккаунт</button>
          <button type="button" onClick={() => setDeletePreview(null)} className="rounded border px-3 py-2">Отмена</button></div>
      </section> : null}
    </div>
  );
}
