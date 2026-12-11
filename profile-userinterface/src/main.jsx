import React from "react";
import ReactDOM from "react-dom/client";
import {createBrowserRouter, RouterProvider} from "react-router-dom";
import App from "./App.jsx";
import ProfileFormWrapper from "./components/ProfileFormWrapper.jsx";
import SubmissionList from "./components/SubmissionList.jsx";
import ValidationReportDetail from "./components/validation_reports/ValidationReportDetail.jsx";
import FileValidationReport from "./components/validation_reports/FileValidationReport.jsx";
import ErrorPage from "./components/errorPage.jsx";

// eslint-disable-next-line no-unused-vars
import {DEFAULT_PROFILE_NAME, ROUTER_URL_CREATE, ROUTER_URL_LIST, ROUTER_URL_EDIT, LOCAL_ROUTER_BASE_URL, ROUTER_URL_VALIDATIONS} from "./settings.jsx";

import {loader as submissionsLoader} from "./utils/SubmissionsLoader.jsx";

let profileName = DEFAULT_PROFILE_NAME;
if (window.props !== undefined) {
    profileName = window.props.profile_name || DEFAULT_PROFILE_NAME;
}

localStorage.setItem("profileName", profileName);

// TODO: switch to LOCAL_ROUTER_BASE_URL for local development with hot reloading via, npm run dev
//  and use PROFILE_URL_PREFIX etc. for django served app in dev & production
const base = LOCAL_ROUTER_BASE_URL;

const router = createBrowserRouter([
    {
        path: base,
        element: <App baseUrl={base}/>,
        errorElement: <ErrorPage/>,
        children: [
            {
                path: ROUTER_URL_LIST,
                element: <SubmissionList />,
            },
            {path: ROUTER_URL_CREATE, element: <ProfileFormWrapper/>},
            {
                path: ROUTER_URL_EDIT + ":brokerageId/",
                element: <ProfileFormWrapper/>,
            },
            {
                path: ROUTER_URL_VALIDATIONS + ":brokerageId/validation-report/:reportId/",
                element: <ValidationReportDetail/>,
            },
            {
                path: ROUTER_URL_VALIDATIONS + ":brokerageId/files/",
                element: <FileValidationReport/>,
            },
        ],
    },
]);

ReactDOM.createRoot(document.getElementById("root")).render(
    <React.StrictMode>
        <RouterProvider router={router}/>
    </React.StrictMode>
);
