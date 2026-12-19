/* Linux host for the same local HTML and line-based protocol as ArchiveWindow.cs.
 * Build with gcc using pkg-config --cflags --libs webkit2gtk-4.1. */
#include <gtk/gtk.h>
#include <webkit2/webkit2.h>
#include <stdio.h>
#include <string.h>

#define HOME_URI "vodapp://local/archive.html"
static GtkWidget *window;
static WebKitWebView *view;
static gboolean ready, shown, navigated;
static int result = 0;

static void quit(void) { gtk_main_quit(); }
static void fail(void) {
    puts("{\"cmd\":\"failed\"}");
    result = 1;
    quit();
}
static gboolean deadline(gpointer data) {
    if (!shown) fail();
    return G_SOURCE_REMOVE;
}

/* No HTTP listener, path joins with untrusted input or unrestricted file:// access. */
static void resource(WebKitURISchemeRequest *request, gpointer data) {
    static const char *assets[][2] = {
        {"archive.html", "text/html; charset=utf-8"}, {"linux.js", "application/javascript"},
        {"archive.js", "application/javascript"}, {"archive.css", "text/css"},
        {"desktop.css", "text/css"}, {"assets/type/Manrope.ttf", "font/ttf"},
        {"assets/type/Oswald.ttf", "font/ttf"}, {"assets/type/PlexMono.ttf", "font/ttf"}
    };
    const char *uri = webkit_uri_scheme_request_get_uri(request);
    for (guint i = 0; i < G_N_ELEMENTS(assets); ++i) {
        if (!g_str_has_prefix(uri, "vodapp://local/") ||
            strcmp(uri + strlen("vodapp://local/"), assets[i][0])) continue;
        g_autofree char *path = g_build_filename("view", assets[i][0], NULL);
        char *contents = NULL;
        gsize size;
        if (!g_file_get_contents(path, &contents, &size, NULL)) break;
        if (i == 0) {
            GString *html = g_string_new_len(contents, size);
            g_free(contents);
            g_string_replace(html, "<script src=\"archive.js\"", "<script src=\"linux.js\"></script><script src=\"archive.js\"", 1);
            size = html->len;
            contents = g_string_free(html, FALSE);
        }
        g_autoptr(GInputStream) stream = g_memory_input_stream_new_from_data(contents, size, g_free);
        webkit_uri_scheme_request_finish(request, stream, size, assets[i][1]);
        return;
    }
    g_autoptr(GError) error = g_error_new_literal(G_IO_ERROR, G_IO_ERROR_NOT_FOUND, "Unknown resource");
    webkit_uri_scheme_request_finish_error(request, error);
}

static gboolean policy(WebKitWebView *web, WebKitPolicyDecision *decision,
                       WebKitPolicyDecisionType kind, gpointer data) {
    if (kind == WEBKIT_POLICY_DECISION_TYPE_RESPONSE) return FALSE;
    if (!navigated && kind == WEBKIT_POLICY_DECISION_TYPE_NAVIGATION_ACTION) {
        WebKitNavigationAction *action = webkit_navigation_policy_decision_get_navigation_action(
            WEBKIT_NAVIGATION_POLICY_DECISION(decision));
        if (!g_strcmp0(webkit_uri_request_get_uri(webkit_navigation_action_get_request(action)), HOME_URI)) {
            navigated = TRUE;
            return FALSE;
        }
    }
    webkit_policy_decision_ignore(decision);
    return TRUE;
}
static gboolean deny_permission(WebKitWebView *web, WebKitPermissionRequest *request, gpointer data) {
    webkit_permission_request_deny(request);
    return TRUE;
}
static void deny_download(WebKitWebContext *context, WebKitDownload *download, gpointer data) {
    webkit_download_cancel(download);
}
static void run_js(const char *js) {
    webkit_web_view_evaluate_javascript(view, js, -1, NULL, NULL, NULL, NULL, NULL);
}
static gboolean close_request(GtkWidget *widget, GdkEvent *event, gpointer data) {
    if (!shown) return FALSE;
    run_js("document.querySelector('[data-act=close]').click()");
    return TRUE;
}
static void message(WebKitUserContentManager *mgr, WebKitJavascriptResult *value, gpointer data) {
    if (g_strcmp0(webkit_web_view_get_uri(view), HOME_URI)) return;
    JSCValue *v = webkit_javascript_result_get_js_value(value);
    if (!jsc_value_is_string(v)) return;
    g_autofree char *msg = jsc_value_to_string(v);
    if (strpbrk(msg, "\r\n")) return;
    if (msg[0] == '{') {
        ready = TRUE;
        puts(msg);
    } else if (!strcmp(msg, "present") && ready && !shown) {
        shown = TRUE;
        gtk_widget_set_opacity(window, 1);
        gtk_widget_grab_focus(GTK_WIDGET(view));
        puts("{\"cmd\":\"presented\"}");
    } else if (!strcmp(msg, "minimize")) gtk_window_iconify(GTK_WINDOW(window));
    else if (!strcmp(msg, "maximize")) {
        if (gtk_window_is_maximized(GTK_WINDOW(window))) gtk_window_unmaximize(GTK_WINDOW(window));
        else gtk_window_maximize(GTK_WINDOW(window));
    } else if (!strcmp(msg, "drag")) {
        GdkSeat *seat = gdk_display_get_default_seat(gtk_widget_get_display(window));
        int x,y;
        gdk_device_get_position(gdk_seat_get_pointer(seat), NULL, &x,&y);
        gtk_window_begin_move_drag(GTK_WINDOW(window), 1, x,y, GDK_CURRENT_TIME);
    } else if (!strcmp(msg, "dark") || !strcmp(msg, "light")) {
        g_object_set(gtk_settings_get_default(), "gtk-application-prefer-dark-theme", !strcmp(msg,"dark"), NULL);
    }
}
static gboolean resize_window(GtkWidget *widget, GdkEventButton *event, gpointer data) {
    if (event->button != 1 || gtk_window_is_maximized(GTK_WINDOW(window))) return FALSE;
    int x = event->x, y = event->y;
    int w = gtk_widget_get_allocated_width(widget), h = gtk_widget_get_allocated_height(widget);
    int col = x<5 ? 0 : x>=w-5 ? 2 : 1, row = y<5 ? 0 : y>=h-5 ? 2 : 1;
    if (row == 1 && col == 1) return FALSE;
    static const GdkWindowEdge edges[3][3] = {
        {GDK_WINDOW_EDGE_NORTH_WEST,GDK_WINDOW_EDGE_NORTH,GDK_WINDOW_EDGE_NORTH_EAST},
        {GDK_WINDOW_EDGE_WEST,GDK_WINDOW_EDGE_WEST,GDK_WINDOW_EDGE_EAST},
        {GDK_WINDOW_EDGE_SOUTH_WEST,GDK_WINDOW_EDGE_SOUTH,GDK_WINDOW_EDGE_SOUTH_EAST}};
    gtk_window_begin_resize_drag(GTK_WINDOW(window),edges[row][col],1,event->x_root,event->y_root,event->time);
    return TRUE;
}

static GtkWidget *dialog;
static void picked(GtkDialog *dlg, gint response, gpointer data) {
    g_autofree char *name = response == GTK_RESPONSE_ACCEPT ?
        gtk_file_chooser_get_filename(GTK_FILE_CHOOSER(dlg)) : NULL;
    g_autofree char *encoded = name ? g_base64_encode((const guchar *)name, strlen(name)) : g_strdup("");
    printf("picked:%s\n",encoded);
    dialog = NULL;
    gtk_widget_destroy(GTK_WIDGET(dlg));
}
static void pick(const char *request) {
    g_auto(GStrv) fields = g_strsplit(request, ":", 3);
    if (dialog || g_strv_length(fields)!=3) return;
    gboolean uk = !strcmp(fields[2],"uk");
    gboolean folder = !strcmp(fields[1],"ARCHIVE_DIR") || !strcmp(fields[1],"DOWNLOAD_DIR");
    if (!folder && strcmp(fields[1],"video") && strcmp(fields[1],"TWITCH_COOKIES")) return;
    const char *title = folder ? (uk?"Вибрати папку":"Choose folder") : (uk?"Вибрати файл":"Choose file");
    dialog = gtk_file_chooser_dialog_new(title,GTK_WINDOW(window),
        folder?GTK_FILE_CHOOSER_ACTION_SELECT_FOLDER:GTK_FILE_CHOOSER_ACTION_OPEN,
        uk?"Скасувати":"Cancel",GTK_RESPONSE_CANCEL,uk?"Вибрати":"Select",GTK_RESPONSE_ACCEPT,NULL);
    gtk_window_set_modal(GTK_WINDOW(dialog),TRUE);
    gtk_file_chooser_set_local_only(GTK_FILE_CHOOSER(dialog),TRUE);
    g_signal_connect(dialog,"response",G_CALLBACK(picked),NULL);
    gtk_widget_show(dialog);
}
static gboolean input(GIOChannel *channel, GIOCondition cond, gpointer data) {
    if (cond & (G_IO_ERR|G_IO_HUP)) { quit(); return G_SOURCE_REMOVE; }
    for (;;) {
        g_autofree char *line = NULL;
        GIOStatus status = g_io_channel_read_line(channel, &line, NULL, NULL, NULL);
        if (status == G_IO_STATUS_AGAIN) return G_SOURCE_CONTINUE;
        if (status != G_IO_STATUS_NORMAL || !strcmp(g_strchomp(line),"exit")) {
            quit(); return G_SOURCE_REMOVE;
        }
        if (!strcmp(line,"focus")) gtk_window_present(GTK_WINDOW(window));
        else if (ready && g_str_has_prefix(line,"picker:")) pick(line);
        else if (ready && *line=='{') {
            g_autofree char *encoded = g_base64_encode((const guchar *)line,strlen(line));
            g_autofree char *js = g_strdup_printf("window.receiveArchiveData('%s')", encoded);
            run_js(js);
        }
    }
}
static void terminated(WebKitWebView *web, WebKitWebProcessTerminationReason reason, gpointer data) {
    fail();
}
int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1],"--probe")) return 0;
    setvbuf(stdout,NULL,_IOLBF,0);
    g_set_prgname("twitch-vod-archiver");
    gtk_init(&argc,&argv);
    window = gtk_window_new(GTK_WINDOW_TOPLEVEL);
    gtk_window_set_title(GTK_WINDOW(window), argc>1?argv[1]:"Twitch VOD Archiver");
    gtk_window_set_default_size(GTK_WINDOW(window),1080,680);
    gtk_widget_set_size_request(window,720,540);
    gtk_window_set_decorated(GTK_WINDOW(window),FALSE);
    gtk_window_set_icon_from_file(GTK_WINDOW(window),"archiver.ico",NULL);
    gtk_widget_set_opacity(window,0);
    g_signal_connect(window,"delete-event",G_CALLBACK(close_request),NULL);
    g_signal_connect(window,"destroy",G_CALLBACK(quit),NULL);
    WebKitWebContext *context = webkit_web_context_new_ephemeral();
    webkit_web_context_register_uri_scheme(context,"vodapp",resource,NULL,NULL);
    WebKitSecurityManager *security = webkit_web_context_get_security_manager(context);
    webkit_security_manager_register_uri_scheme_as_secure(security,"vodapp");
    webkit_security_manager_register_uri_scheme_as_cors_enabled(security,"vodapp");
    g_signal_connect(context,"download-started",G_CALLBACK(deny_download),NULL);
    view = WEBKIT_WEB_VIEW(webkit_web_view_new_with_context(context));
    WebKitSettings *settings = webkit_web_view_get_settings(view);
    webkit_settings_set_enable_developer_extras(settings,FALSE);
    webkit_settings_set_enable_write_console_messages_to_stdout(settings,FALSE);
    webkit_settings_set_enable_page_cache(settings,FALSE);
    WebKitUserContentManager *mgr = webkit_web_view_get_user_content_manager(view);
    g_signal_connect(mgr,"script-message-received::desktop",G_CALLBACK(message),NULL);
    if(!webkit_user_content_manager_register_script_message_handler(mgr,"desktop")) return 1;
    g_signal_connect(view,"decide-policy",G_CALLBACK(policy),NULL);
    g_signal_connect(view,"permission-request",G_CALLBACK(deny_permission),NULL);
    g_signal_connect(view,"web-process-terminated",G_CALLBACK(terminated),NULL);
    g_signal_connect(view,"button-press-event",G_CALLBACK(resize_window),NULL);
    gtk_container_add(GTK_CONTAINER(window),GTK_WIDGET(view));
    GIOChannel *channel=g_io_channel_unix_new(0);
    g_io_channel_set_flags(channel,G_IO_FLAG_NONBLOCK,NULL);
    g_io_add_watch(channel,G_IO_IN|G_IO_HUP|G_IO_ERR,input,NULL);
    g_timeout_add_seconds(30,deadline,NULL);
    gtk_widget_show_all(window);
    webkit_web_view_load_uri(view,HOME_URI);
    gtk_main();
    g_io_channel_unref(channel);
    g_object_unref(context);
    return result;
}
