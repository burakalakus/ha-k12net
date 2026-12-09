import hashlib
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.helpers import selector
import voluptuous as vol
from .const import DOMAIN,DEFAULT_AI,DEFAULT_PORTAL_ID
from .client import Client,AuthenticationError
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
            if not user_input.get('allow_ai'):
                errors['base']='consent_required'
            elif self.hass.states.get(user_input['ai_entity']) is None:
                errors['base']='ai_unavailable'
            else:
                client=None
                try:
                    client=Client(user_input)
                    await client.unread()
                    await self.async_set_unique_id(hashlib.sha256((user_input['portal_subdomain']+':'+user_input['username'].casefold()).encode()).hexdigest())
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title='K12Net School Tasks',data=user_input)
                except AuthenticationError: errors['base']='invalid_auth'
                except AbortFlow: raise
                except Exception: errors['base']='cannot_connect'
                finally:
                    if client: await client.close()
        data=user_input or {}
        fields={vol.Required('auth_subdomain',default=data.get('auth_subdomain','okul')):str,
                vol.Required('portal_subdomain',default=data.get('portal_subdomain','')):str,
                vol.Required('portal_id',default=data.get('portal_id',DEFAULT_PORTAL_ID)):str,
                vol.Required('username',default=data.get('username','')):str,
                vol.Required('password'):selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
                vol.Required('list_name',default=data.get('list_name','Okul')):str,
                vol.Required('ai_entity',default=data.get('ai_entity',DEFAULT_AI)):selector.EntitySelector(selector.EntitySelectorConfig(domain='ai_task')),
                vol.Required('poll_minutes',default=data.get('poll_minutes',DEFAULT_POLL_MINUTES)):vol.All(vol.Coerce(int),vol.Range(min=MIN_POLL_MINUTES,max=MAX_POLL_MINUTES)),
                vol.Required('lookback_days',default=data.get('lookback_days',7)):vol.All(vol.Coerce(int),vol.Range(min=1,max=30)),
                vol.Required('allow_ai',default=False):bool}
        return self.async_show_form(step_id='user',data_schema=vol.Schema(fields),errors=errors)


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
                    await self.async_set_unique_id(hashlib.sha256((candidate["portal_subdomain"]+":"+candidate["username"].casefold()).encode()).hexdigest())
                    self._abort_if_unique_id_mismatch(reason="different_account")
                    return self.async_update_reload_and_abort(entry, data_updates=candidate)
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
            vol.Required("auth_subdomain", default=values.get("auth_subdomain", "okul")): str,
            vol.Required("portal_subdomain", default=values.get("portal_subdomain", "")): str,
            vol.Required("portal_id", default=values.get("portal_id", "")): str,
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
