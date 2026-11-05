from rest_framework.pagination import PageNumberPagination


class StandardPagination(PageNumberPagination):
    """20 per page by default; the web asks `?page_size=10`, the mobile app follows `next`."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100
