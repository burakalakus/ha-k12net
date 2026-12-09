import hashlib
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.helpers import selector
import voluptuous as vol
from .const import DOMAIN,DEFAULT_AI,DEFAULT_PORTAL_ID
from .client import Client,AuthenticationError,MFARequired,PasswordChangeRequired
from .portal import account_identity
from .prompt import (DEFAULT_POLL_MINUTES, MIN_POLL_MINUTES, MAX_POLL_MINUTES,
                     DEFAULT_LOOKBACK_DAYS, DEFAULT_PROMPT, MAX_PROMPT_LENGTH, effective_config)
class Flow(config_entries.ConfigFlow,domain=DOMAIN):
    VERSION=2
    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return K12OptionsFlow()
    async def async_step_user(self,user_input=None):
        errors={}
        if user_input is not None:
            credentials={'auth_subdomain':'okul','username':user_input['username'].strip(),
                         'password':user_input['password']}
            client=None
            try:
                client=Client(credentials)
                portals=await client.discover_portals()
                if not portals:
                    errors['base']='no_portals'
                else:
                    self._credentials=credentials
                    self._portals=portals
                    if len(portals)==1:
                        self._selected=next(iter(portals))
                        return await self.async_step_settings()
                    return await self.async_step_portal()
            except MFARequired: errors['base']='mfa_required'
            except PasswordChangeRequired: errors['base']='password_change_required'
            except AuthenticationError: errors['base']='invalid_auth'
            except AbortFlow: raise
            except Exception: errors['base']='cannot_connect'
            finally:
                if client: await client.close()
        return self.async_show_form(step_id='user',data_schema=vol.Schema({
            vol.Required('username',default=(user_input or {}).get('username','')):str,
            vol.Required('password'):selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
        }),errors=errors)

    async def async_step_portal(self,user_input=None):
        errors={}
        if user_input is not None:
            selected=user_input['portal']
            if selected in self._portals:
                self._selected=selected
                return await self.async_step_settings()
            errors['base']='no_portals'
        options=[{'value':key,'label':value['label']} for key,value in self._portals.items()]
        return self.async_show_form(step_id='portal',data_schema=vol.Schema({
            vol.Required('portal'):selector.SelectSelector(selector.SelectSelectorConfig(
                options=options,mode=selector.SelectSelectorMode.DROPDOWN)),
        }),errors=errors)

    async def async_step_settings(self,user_input=None):
        errors={}
        portal=self._portals[self._selected]
        if user_input is not None:
            candidate={**self._credentials,**user_input,
                       'portal_id':portal['portal_id'],'portal_subdomain':portal['portal_subdomain']}
            candidate['list_name']=candidate['list_name'].strip()
            if not candidate.get('allow_ai'):
                errors['base']='consent_required'
            elif not candidate['list_name']:
                errors['list_name']='invalid_list_name'
            elif not candidate['ai_entity'].startswith('ai_task.') or self.hass.states.get(candidate['ai_entity']) is None:
                errors['base']='ai_unavailable'
            else:
                identity=account_identity(candidate)
                if any(account_identity(e.data)==identity for e in self._async_current_entries()):
                    self._credentials={}
                    return self.async_abort(reason='already_configured')
                client=None
                try:
                    client=Client(candidate)
                    await client.unread()
                    await self.async_set_unique_id(hashlib.sha256(':'.join(identity).encode()).hexdigest())
                    self._abort_if_unique_id_configured()
                    self._credentials={}
                    return self.async_create_entry(title='K12Net School Tasks',data=candidate)
                except MFARequired: errors['base']='mfa_required'
                except PasswordChangeRequired: errors['base']='password_change_required'
                except AuthenticationError: errors['base']='invalid_auth'
                except AbortFlow: raise
                except Exception: errors['base']='cannot_connect'
                finally:
                    if client: await client.close()
        values=user_input or {}
        return self.async_show_form(step_id='settings',data_schema=vol.Schema({
            vol.Required('list_name',default=values.get('list_name','Okul')):str,
            vol.Required('ai_entity',default=values.get('ai_entity',DEFAULT_AI)):selector.EntitySelector(selector.EntitySelectorConfig(domain='ai_task')),
            vol.Required('poll_minutes',default=values.get('poll_minutes',DEFAULT_POLL_MINUTES)):vol.All(vol.Coerce(int),vol.Range(min=MIN_POLL_MINUTES,max=MAX_POLL_MINUTES)),
            vol.Required('lookback_days',default=values.get('lookback_days',DEFAULT_LOOKBACK_DAYS)):vol.All(vol.Coerce(int),vol.Range(min=1,max=30)),
            vol.Required('allow_ai',default=False):bool,
        }),description_placeholders={'portal':portal['label']},errors=errors)

    async def async_step_reconfigure(self, user_input=None):
        """Validate account configuration without exposing the saved password."""
        entry = self._get_reconfigure_entry()
        original = dict(entry.data)
        errors = {}
        values = original if user_input is None else user_input
        if user_input is not None:
            candidate = {**original, **user_input}
            candidate["password"] = user_input.get("password") or original["password"]
            for key in ("auth_subdomain", "portal_subdomain", "portal_id", "username", "list_name"):
                candidate[key] = candidate[key].strip()
            candidate["auth_subdomain"] = candidate["auth_subdomain"].lower()
            candidate["portal_subdomain"] = candidate["portal_subdomain"].lower()
            # The stored task ledger and queued read receipts belong to this account.
            # Do not repoint an existing config entry to another account or portal.
            if (candidate["portal_subdomain"].casefold() != original["portal_subdomain"].casefold()
                or candidate["username"].casefold() != original["username"].casefold()
                or candidate["portal_id"].strip("{}").casefold() != original["portal_id"].strip("{}").casefold()):
                errors["base"] = "different_account"
            elif not candidate.get("allow_ai"):
                errors["base"] = "consent_required"
            elif not candidate["list_name"]:
                errors["list_name"] = "invalid_list_name"
            elif not candidate["ai_entity"].startswith("ai_task.") or self.hass.states.get(candidate["ai_entity"]) is None:
                errors["base"] = "ai_unavailable"
            else:
                client = None
                try:
                    client = Client(candidate)
                    await client.unread()
                    if entry.unique_id is not None:
                        await self.async_set_unique_id(entry.unique_id)
                        self._abort_if_unique_id_mismatch(reason="different_account")
                    return self.async_update_reload_and_abort(entry, data_updates=candidate)
                except MFARequired:
                    errors["base"] = "mfa_required"
                except PasswordChangeRequired:
                    errors["base"] = "password_change_required"
                except AuthenticationError:
                    errors["base"] = "invalid_auth"
                except AbortFlow:
                    raise
                except Exception:
                    errors["base"] = "cannot_connect"
                finally:
                    if client is not None:
                        await client.close()
        fields = {
            vol.Required("username", default=values.get("username", "")): str,
            vol.Optional("password"): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            vol.Required("list_name", default=values.get("list_name", "Okul")): str,
            vol.Required("ai_entity", default=values.get("ai_entity", DEFAULT_AI)): selector.EntitySelector(selector.EntitySelectorConfig(domain="ai_task")),
            vol.Required("allow_ai", default=False): bool,
        }
        return self.async_show_form(step_id="reconfigure", data_schema=vol.Schema(fields), errors=errors)

class K12OptionsFlow(config_entries.OptionsFlowWithReload):
    """Configure polling and extraction guidance without changing credentials."""
    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            prompt = user_input["extraction_prompt"].strip()
            if not prompt or len(prompt) > MAX_PROMPT_LENGTH:
                errors["extraction_prompt"] = "invalid_prompt"
            else:
                user_input["extraction_prompt"] = prompt
                return self.async_create_entry(title="", data={**self.config_entry.options, **user_input})
        config = effective_config(self.config_entry)
        values = user_input if user_input is not None else config
        schema = vol.Schema({
            vol.Required("poll_minutes", default=values["poll_minutes"]):
                vol.All(vol.Coerce(int), vol.Range(min=MIN_POLL_MINUTES, max=MAX_POLL_MINUTES)),
            vol.Required("lookback_days", default=values["lookback_days"]):
                vol.All(vol.Coerce(int), vol.Range(min=1, max=30)),
            vol.Required("extraction_prompt", default=values["extraction_prompt"]):
                selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
        })
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
