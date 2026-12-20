// Setup page for TA-llmgateway. Simple XML strips inline scripts, so this must stay in its own file.
require(["jquery", "splunkjs/mvc/simplexml/ready!"], function($) {
  var APP = "TA-llmgateway";
  var BASE = Splunk.util.make_url("/splunkd/__raw/servicesNS/nobody/" + APP);
  var SETTINGS = BASE + "/configs/conf-ta_llmgateway_settings/bifrost";
  var PASSWORDS = BASE + "/storage/passwords";
  var FIELDS = ["db_path", "pg_host", "pg_port", "pg_database", "pg_user", "batch_size"];
  var inputUrl = null;  // REST URL of the bifrost_logs.py scripted input

  function call(type, url, data) {
    return $.ajax({
      type: type, url: url, dataType: "json",
      data: $.extend({output_mode: "json"}, data),
      headers: type === "POST" ? {"X-Splunk-Form-Key": Splunk.util.getFormKey()} : {}
    });
  }
  function field(name) { return $("#" + name); }
  function show(id, text) { $("#ok,#err").hide(); $("#" + id).text(text).show(); }
  function reason(xhr) {
    var r = xhr.responseJSON;
    return r && r.messages && r.messages[0] ? r.messages[0].text : "HTTP " + xhr.status;
  }

  // Create the encrypted password, or update it if it already exists.
  function savePassword(value) {
    if (!value) { return $.Deferred().resolve().promise(); }
    return call("POST", PASSWORDS + "/" + encodeURIComponent(APP + ":pg_password:"), {password: value})
      .then(null, function(xhr) {
        if (xhr.status !== 404) { return xhr; }
        return call("POST", PASSWORDS, {realm: APP, name: "pg_password", password: value});
      });
  }

  function load() {
    var settings = call("GET", SETTINGS).then(function(r) {
      var c = r.entry[0].content;
      FIELDS.forEach(function(k) { if (c[k]) { field(k).val(c[k]); } });
      load.legacyPassword = c.pg_password || "";
    });
    // Find the input instead of building its name: the path differs between Windows and Linux.
    var script = call("GET", BASE + "/data/inputs/script", {count: 0, search: "bifrost_logs.py"}).then(function(r) {
      var e = r.entry.filter(function(x) { return x.acl.app === APP; })[0];
      if (!e) { return; }
      inputUrl = Splunk.util.make_url("/splunkd/__raw" + e.links.edit);
      $("#idx").val(e.content.index);
      $("#ivl").val(e.content.interval);
      $("#disabled_flag").val(e.content.disabled ? "true" : "false");
    });
    $.when(settings, script).fail(function(xhr) {
      show("err", "Could not load the current settings (admin access is needed): " + reason(xhr));
    });
  }

  function save() {
    var data = {};
    FIELDS.forEach(function(k) { data[k] = $.trim(field(k).val()); });
    if (!data.db_path && !data.pg_host) { return show("err", "Enter either a SQLite path or a PostgreSQL host."); }
    if (data.pg_host && !data.pg_user) { return show("err", "Enter the PostgreSQL user."); }
    if (!inputUrl) { return show("err", "The scripted input was not found. Reload the page."); }

    var disabled = $("#disabled_flag").val() === "true";
    $("#savebtn").prop("disabled", true);
    savePassword(field("pg_password").val() || load.legacyPassword)
      .then(function() {
        // Remove the plain-text password that 0.3.7 and older kept here.
        if (load.legacyPassword) { data.pg_password = ""; }
        return call("POST", SETTINGS, data);
      })
      .then(function() {
        return call("POST", inputUrl, {
          index: $.trim($("#idx").val()), interval: $("#ivl").val(), disabled: disabled ? 1 : 0
        });
      })
      .then(function() {
        return call("POST", Splunk.util.make_url("/splunkd/__raw/services/apps/local/" + APP), {configured: 1});
      })
      .done(function() {
        load.legacyPassword = "";
        field("pg_password").val("");
        show("ok", disabled ? "Saved. The Bifrost input is disabled."
          : "Saved. Backend: " + (data.pg_host ? "PostgreSQL (" + data.pg_host + ")" : "SQLite") +
            ". New events go to index=" + $("#idx").val() + " every " + $("#ivl").val() +
            "s. Check $SPLUNK_HOME/var/log/splunk/ta_llmgateway.log if none arrive.");
      })
      .fail(function(xhr) { show("err", "Not saved: " + reason(xhr)); })
      .always(function() { $("#savebtn").prop("disabled", false); });
  }

  load();
  $("#savebtn").on("click", save);
});
