
import markdown
import bleach
from bs4 import BeautifulSoup


def render_markdown(text):
    if not text:
        return ""

    # Convert Markdown to HTML
    html = markdown.markdown(
        text,
        extensions=[
            "extra",
            "nl2br",
            "fenced_code",
            "tables"
        ]
    )

    # Sanitize generated HTML
    allowed_tags = bleach.sanitizer.ALLOWED_TAGS | {
        "p", "h1", "h2", "h3", "h4",
        "pre", "code", "blockquote",
        "ul", "ol", "li", "hr",
        "table", "thead", "tbody",
        "tr", "th", "td", "br",
        "div", "span"
    }

    html = bleach.clean(
        html,
        tags=allowed_tags,
        attributes={
            "a": ["href", "title"],
            "code": ["class"],
            "th": ["align"],
            "td": ["align"],
        },
        protocols=["http", "https", "mailto"]
    )

    # Apply Tailwind classes to generated HTML
    soup = BeautifulSoup(html, "html.parser")

    styles = {
        "h1": "text-2xl font-bold text-white mt-6 mb-3",
        "h2": "text-xl font-bold text-white mt-6 mb-3",
        "h3": "text-lg font-semibold text-white mt-5 mb-2",
        "h4": "text-base font-semibold text-white mt-4 mb-2",
        "p": "text-sm leading-7 text-gray-300 mb-4",
        "strong": "font-semibold text-white",
        "em": "italic text-gray-200",
        "a": "text-indigo-400 hover:text-indigo-300 underline",
        "ul": "list-disc pl-6 space-y-2 text-sm text-gray-300 mb-4",
        "ol": "list-decimal pl-6 space-y-2 text-sm text-gray-300 mb-4",
        "li": "leading-6",
        "blockquote": "border-l-4 border-indigo-500 pl-4 py-1 my-4 text-gray-400 italic",
        "pre": "bg-gray-900 border border-gray-700 rounded-lg p-4 overflow-x-auto my-4",
        "code": "text-indigo-300 bg-gray-900 rounded px-1 py-0.5 text-sm",
        "hr": "border-gray-700 my-6",
        "table": "w-full text-sm text-gray-300 border-collapse my-4",
        "th": "text-left font-semibold text-white bg-gray-900 p-3 border border-gray-700",
        "td": "p-3 border border-gray-700",
    }

    for tag, classes in styles.items():
        for element in soup.find_all(tag):
            element["class"] = classes.split()

    return str(soup)
